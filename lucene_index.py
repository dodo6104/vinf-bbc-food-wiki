import os
import re
import time
import json

import lucene
import pyarrow.parquet as pq

from config import DATA_DIR
from indexer import minutes

ENRICHED_PATH = os.path.join(DATA_DIR, "spark", "joined", "recipes_enriched")
LUCENE_INDEX_DIR = os.path.join(DATA_DIR, "lucene_index")

SEARCH_FIELDS = {
    "name": 3.0, "dish_alias": 2.5, "dish": 2.0, "keywords": 1.5, "ingredients": 1.0,
    "description": 1.0, "cuisine": 1.0, "wiki_cuisine": 1.0, "origin": 1.0, "author": 1.0,
    "category": 0.8, "wiki_category": 0.6, "dish_ingredients": 0.5, "wiki_ingredients": 0.5,
    "course": 0.5, "wiki_abstract": 0.3, "instructions": 0.3,
    "article_title": 3.0, "article_alias": 2.5, "article_origin": 1.0, "article_category": 0.6,
    "article_ingredients": 0.5, "article_course": 0.5, "article_abstract": 0.3,
}
KEYWORD_FIELDS = {"id", "type", "ingredient", "diet", "origin_exact"}
RECIPE_BOOST = 1.0
WIKI_BOOST = 0.5
BBC_FIELDS = {"name", "keywords", "ingredients", "description", "cuisine", "author", "category", "instructions"}
RE_BROKEN_VALUE = re.compile(r"\[\[|\]\]|=|\bpx\b|\.svg")
VAGUE_ORIGINS = {"worldwide", "global", "international", "unknown", "various", "national", "multiple"}


def useful_origin(value):
    return (not RE_BROKEN_VALUE.search(value) and value.lower() not in VAGUE_ORIGINS
            and len(value.split()) <= 5)

_vm = None


def init_lucene():
    global _vm
    if _vm is None:
        _vm = lucene.initVM(vmargs=["-Djava.awt.headless=true"])
    else:
        _vm.attachCurrentThread()
    return _vm


def make_analyzer():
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
            return 100

    per_field = HashMap()
    for field in KEYWORD_FIELDS:
        per_field.put(field, KeywordAnalyzer())
    return PerFieldAnalyzerWrapper(RecipeAnalyzer(), per_field)


def to_int(text):
    digits = "".join(c for c in (text or "") if c.isdigit())
    return int(digits[:3]) if digits else None


def new_document(doc_id, doc_type, boost, url):
    from org.apache.lucene.document import (Document, Field, StringField, StoredField, KeywordField,
                                            DoubleDocValuesField)
    doc = Document()
    doc.add(StringField("id", doc_id, Field.Store.YES))
    doc.add(KeywordField("type", doc_type, Field.Store.YES))
    doc.add(DoubleDocValuesField("boost", boost))
    doc.add(StoredField("url", url))
    return doc


WIKI_FIELDS = {"dish": "article_title", "dish_alias": "article_alias", "origin": "article_origin",
               "dish_ingredients": "article_ingredients", "wiki_category": "article_category",
               "course": "article_course", "wiki_abstract": "article_abstract"}


def add_wiki_fields(doc, r, all_aliases, names=None):
    from org.apache.lucene.document import Field, TextField, StoredField, KeywordField
    YES, NO = Field.Store.YES, Field.Store.NO
    names = names or {}

    def texts(name, values, store=NO):
        for value in values or []:
            if value:
                doc.add(TextField(names.get(name, name), value, store))

    texts("dish", [r["dish_title"]], YES)
    if all_aliases or (r["dish_n_tokens"] or 0) >= 2:
        texts("dish_alias", r["dish_aliases"])
    origin = [v for v in (r["dish_country"] or []) + (r["dish_region"] or []) if useful_origin(v)]
    texts("origin", origin, YES)
    for value in origin:
        doc.add(KeywordField("origin_exact", value, NO))
    texts("dish_ingredients", r["dish_main_ingredient"], YES)
    texts("wiki_category", r["dish_categories"])
    texts("course", r["dish_course"])
    texts("wiki_abstract", [r["dish_abstract"]], YES)
    if r["dish_url"]:
        doc.add(StoredField("wiki_url", r["dish_url"]))


def wiki_document(r):
    doc = new_document(f"wiki_{r['dish_page_id']}", "wiki", WIKI_BOOST, r["dish_url"])
    add_wiki_fields(doc, r, all_aliases=True, names=WIKI_FIELDS)
    return doc


def recipe_document(r):
    from org.apache.lucene.document import Field, TextField, KeywordField, IntField, DoubleField
    YES, NO = Field.Store.YES, Field.Store.NO
    doc = new_document(r["recipe_id"], "recipe", RECIPE_BOOST, r["url"])

    def text(name, value, store=NO):
        if value:
            doc.add(TextField(name, value, store))

    def texts(name, values, store=NO):
        for value in values or []:
            text(name, value, store)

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

    if r["dish_title"]:
        add_wiki_fields(doc, r, all_aliases=False)
    texts("wiki_cuisine", r["cuisine_titles"])
    texts("wiki_ingredients", r["ingredient_wiki_titles"])
    return doc


def build_lucene_index(enriched_path=ENRICHED_PATH, index_dir=LUCENE_INDEX_DIR):
    init_lucene()
    from java.nio.file import Paths
    from org.apache.lucene.index import IndexWriter, IndexWriterConfig
    from org.apache.lucene.store import FSDirectory

    start = time.time()
    rows = pq.read_table(enriched_path).to_pylist()
    config = IndexWriterConfig(make_analyzer())
    config.setOpenMode(IndexWriterConfig.OpenMode.CREATE)
    writer = IndexWriter(FSDirectory.open(Paths.get(index_dir)), config)
    for r in rows:
        writer.addDocument(recipe_document(r) if r["doc_type"] == "recipe" else wiki_document(r))
    writer.commit()
    n_docs = writer.getDocStats().numDocs
    writer.close()

    recipes = [r for r in rows if r["doc_type"] == "recipe"]
    size = sum(os.path.getsize(os.path.join(index_dir, f)) for f in os.listdir(index_dir))
    stats = {
        "documents": n_docs,
        "recipes": len(recipes),
        "wiki_only": n_docs - len(recipes),
        "recipes_with_wiki_dish": sum(1 for r in recipes if r["dish_title"]),
        "boost": {"recipe": RECIPE_BOOST, "wiki": WIKI_BOOST},
        "index_mb": round(size / 1e6, 1),
        "seconds": round(time.time() - start, 1),
    }
    with open(os.path.join(DATA_DIR, "lucene_index_stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    build_lucene_index()
