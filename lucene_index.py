"""PyLucene index of BBC Food recipes enriched with Wikipedia (output of spark/join_wiki.py).

    docker compose run --rm app python main.py lindex

Schema (one Lucene document = one recipe):

  field             type                         source        why
  ----------------  ---------------------------  ------------  -------------------------------------------
  id                StringField, stored          BBC           unique key (recipe file name)
  url               StoredField                  BBC           link in the results
  name              TextField, stored            BBC           most important text, boosted x3
  description       TextField, stored            BBC           short summary
  keywords          TextField                    BBC           "slow cooker", "christmas", ...
  ingredients       TextField                    BBC           full ingredient lines ("2 chicken breasts")
  ingredient        KeywordField (multi)         BBC           exact ingredient ids for filters (chicken)
  instructions      TextField                    BBC           method, low weight
  category          TextField, stored            BBC           "Main course", "Desserts"
  cuisine           TextField, stored            BBC           "French", "Thai and South-East Asian"
  diet              KeywordField (multi)         BBC           exact filter: vegan, gluten_free, ...
  author            TextField, stored            BBC           "Mary Berry"
  rating            DoubleField, stored          BBC           Range query + sort (rating >= 4)
  rating_count      IntField, stored             BBC           popularity, tie-break
  prep_minutes      IntField, stored             BBC           Range query (prep time <= 20)
  total_minutes     IntField, stored             BBC           Range query (ready in <= 30)
  servings          IntField, stored             BBC           Range query
  dish              TextField, stored            Wikipedia     joined dish article title ("Chicken chasseur")
  dish_alias        TextField (multi)            Wikipedia     alternate names + redirects ("poulet chasseur")
  origin            TextField (multi), stored    Wikipedia     country + region of the dish ("France")
  dish_ingredients  TextField (multi), stored    Wikipedia     typical main ingredients of the dish
  wiki_category     TextField (multi)            Wikipedia     "French cuisine", "Chicken dishes", "Vegan cuisine"
  course            TextField (multi)            Wikipedia     "Appetizer", "Dessert"
  wiki_cuisine      TextField (multi)            Wikipedia     joined cuisine article ("French cuisine")
  wiki_ingredients  TextField (multi)            Wikipedia     joined ingredient articles ("Cream", "Garlic")
  wiki_abstract     TextField, stored            Wikipedia     first paragraph of the dish article
  wiki_url          StoredField                  Wikipedia     link to the dish article

Text fields use RecipeAnalyzer (standard tokenizer, possessive, lowercase, ASCII folding,
English stopwords, Porter stemmer), so "Niçoise" = "nicoise" and "chickens" = "chicken".
"""
import os
import time
import json

import lucene
import pyarrow.parquet as pq

from config import DATA_DIR
from indexer import minutes

ENRICHED_PATH = os.path.join(DATA_DIR, "spark", "joined", "recipes_enriched")
LUCENE_INDEX_DIR = os.path.join(DATA_DIR, "lucene_index")

# fields searched by default (field -> boost); the rest is used by explicit field:value queries
SEARCH_FIELDS = {
    "name": 3.0, "dish_alias": 2.5, "dish": 2.0, "keywords": 1.5, "ingredients": 1.0,
    "description": 1.0, "cuisine": 1.0, "wiki_cuisine": 1.0, "origin": 1.0, "author": 1.0,
    "category": 0.8, "wiki_category": 0.6, "dish_ingredients": 0.5, "wiki_ingredients": 0.5,
    "course": 0.5, "wiki_abstract": 0.3, "instructions": 0.3,
}
KEYWORD_FIELDS = {"id", "ingredient", "diet"}

_vm = None


def init_lucene():
    global _vm
    if _vm is None:
        _vm = lucene.initVM(vmargs=["-Djava.awt.headless=true"])
    else:
        _vm.attachCurrentThread()
    return _vm


def make_analyzer():
    """PerFieldAnalyzerWrapper: RecipeAnalyzer for text, KeywordAnalyzer for exact fields."""
    from java.util import HashMap
    from org.apache.lucene.analysis import Analyzer, LowerCaseFilter, StopFilter
    from org.apache.lucene.analysis.core import KeywordAnalyzer
    from org.apache.lucene.analysis.en import EnglishAnalyzer, EnglishPossessiveFilter, PorterStemFilter
    from org.apache.lucene.analysis.miscellaneous import ASCIIFoldingFilter, PerFieldAnalyzerWrapper
    from org.apache.lucene.analysis.standard import StandardTokenizer
    from org.apache.pylucene.analysis import PythonAnalyzer

    class RecipeAnalyzer(PythonAnalyzer):
        def createComponents(self, field_name):
            source = StandardTokenizer()
            stream = EnglishPossessiveFilter(source)
            stream = LowerCaseFilter(stream)
            stream = ASCIIFoldingFilter(stream)
            stream = StopFilter(stream, EnglishAnalyzer.ENGLISH_STOP_WORDS_SET)
            stream = PorterStemFilter(stream)
            return Analyzer.TokenStreamComponents(source, stream)

        def getPositionIncrementGap(self, field_name):
            # values of a multi-valued field must not form one phrase
            # ("chicken" + "chasseur" from two different aliases)
            return 100

    per_field = HashMap()
    for field in KEYWORD_FIELDS:
        per_field.put(field, KeywordAnalyzer())
    return PerFieldAnalyzerWrapper(RecipeAnalyzer(), per_field)


def to_int(text):
    digits = "".join(c for c in (text or "") if c.isdigit())
    return int(digits[:3]) if digits else None


def recipe_document(r):
    """One row of recipes_enriched -> Lucene Document."""
    from org.apache.lucene.document import (Document, Field, TextField, StringField, StoredField,
                                            KeywordField, IntField, DoubleField)
    YES, NO = Field.Store.YES, Field.Store.NO
    doc = Document()

    def text(name, value, store=NO):
        if value:
            doc.add(TextField(name, value, store))

    def texts(name, values, store=NO):
        for value in values or []:
            text(name, value, store)

    doc.add(StringField("id", r["recipe_id"], YES))
    doc.add(StoredField("url", r["url"]))
    text("name", r["name"], YES)
    text("description", r["description"], YES)
    text("keywords", r["keywords"])
    text("ingredients", "\n".join(r["ingredients"] or []))
    text("instructions", "\n".join(r["instructions"] or []))
    text("category", r["category"], YES)
    text("cuisine", r["cuisine"], YES)
    text("author", r["author"], YES)
    for ingredient in r["ingredient_ids"] or []:
        doc.add(KeywordField("ingredient", ingredient, NO))
    for diet in r["diets"] or []:
        doc.add(KeywordField("diet", diet, YES))

    if r["rating_value"] is not None:
        doc.add(DoubleField("rating", float(r["rating_value"]), YES))
    if r["rating_count"] is not None:
        doc.add(IntField("rating_count", int(r["rating_count"]), YES))
    prep, cook = minutes(r["prep_time"]), minutes(r["cook_time"])
    if prep is not None:
        doc.add(IntField("prep_minutes", prep, YES))
    if prep is not None and cook is not None:
        doc.add(IntField("total_minutes", prep + cook, YES))
    servings = to_int(r["servings"])
    if servings is not None:
        doc.add(IntField("servings", servings, YES))

    # --- Wikipedia ---
    text("dish", r["dish_title"], YES)
    texts("dish_alias", r["dish_aliases"])
    texts("origin", (r["dish_country"] or []) + (r["dish_region"] or []), YES)
    texts("dish_ingredients", r["dish_main_ingredient"], YES)
    texts("wiki_category", r["dish_categories"])
    texts("course", r["dish_course"])
    texts("wiki_cuisine", r["cuisine_titles"])
    texts("wiki_ingredients", r["ingredient_wiki_titles"])
    text("wiki_abstract", r["dish_abstract"], YES)
    if r["dish_url"]:
        doc.add(StoredField("wiki_url", r["dish_url"]))
    return doc


def build_lucene_index(enriched_path=ENRICHED_PATH, index_dir=LUCENE_INDEX_DIR):
    init_lucene()
    from java.nio.file import Paths
    from org.apache.lucene.index import IndexWriter, IndexWriterConfig
    from org.apache.lucene.store import FSDirectory

    start = time.time()
    rows = pq.read_table(enriched_path).to_pylist()
    config = IndexWriterConfig(make_analyzer())
    config.setOpenMode(IndexWriterConfig.OpenMode.CREATE)  # the index is rebuilt from scratch
    writer = IndexWriter(FSDirectory.open(Paths.get(index_dir)), config)
    for r in rows:
        writer.addDocument(recipe_document(r))
    writer.commit()
    n_docs = writer.getDocStats().numDocs
    writer.close()

    size = sum(os.path.getsize(os.path.join(index_dir, f)) for f in os.listdir(index_dir))
    stats = {
        "documents": n_docs,
        "with_wiki_dish": sum(1 for r in rows if r["dish_title"]),
        "index_mb": round(size / 1e6, 1),
        "seconds": round(time.time() - start, 1),
    }
    with open(os.path.join(DATA_DIR, "lucene_index_stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    build_lucene_index()
