"""Search in the PyLucene index (lucene_index.py).

    docker compose run --rm app python main.py lsearch "poulet chasseur"
    docker compose run --rm app python main.py lsearch "slow cooker chicken rated above 4"
    docker compose run --rm app python main.py lsearch 'name:"chicken curry" AND NOT ingredients:coconut'
    docker compose run --rm app python main.py lsearch --like-dish "chicken chasseur"

Query types used:
  Boolean   - the final query is a BooleanQuery: MUST (text), FILTER (ranges, diets), MUST_NOT ("without X");
              the user can also write AND / OR / NOT / + / - (classic Lucene syntax)
  Term      - exact filters on keyword fields: diet:vegan, ingredient:chicken
  Phrase    - "chicken chasseur" (quotes), alias phrases
  Fuzzy     - chiken~ (typos, Levenshtein distance <= 2)
  Range     - IntField / DoubleField range queries: rating >= 4, prep_minutes <= 20
  Prefix    - choco* (wildcard)
  Field     - field:value for any indexed field (origin:france, author:"mary berry")

Natural-language parts of a query are recognized with regexes and turned into structured
queries before the rest goes to the MultiFieldQueryParser:
  "rated above 4"            -> DoubleField range  rating > 4
  "prep time under 20 min"   -> IntField range     prep_minutes <= 20
  "ready in under 30 minutes"-> IntField range     total_minutes <= 30
  "vegan", "gluten-free"     -> TermQuery filter   diet:vegan, diet:gluten_free
  "without eggs"             -> MUST_NOT           ingredients:eggs
"""
import os
import re
import json
import time

import lucene

from config import RESOURCES_DIR
from lucene_index import init_lucene, make_analyzer, LUCENE_INDEX_DIR, SEARCH_FIELDS

# "french" -> ["France"]: nationality in a query -> countries of origin from Wikipedia
with open(os.path.join(RESOURCES_DIR, "demonyms.json"), encoding="utf-8") as f:
    DEMONYMS = json.load(f)
RE_DEMONYM = re.compile(r"\b(" + "|".join(sorted(map(re.escape, DEMONYMS), key=len, reverse=True)) + r")\b", re.I)

DIETS = {"vegan": "vegan", "vegetarian": "vegetarian", "gluten free": "gluten_free",
         "dairy free": "dairy_free", "egg free": "egg_free", "nut free": "nut_free",
         "healthy": "healthy", "pregnancy friendly": "pregnancy_friendly"}

RE_RATING = re.compile(
    r"\b(?:rated|rating|with a rating)\s+(above|over|more than|at least|of at least|>=|>)\s*(\d(?:\.\d+)?)", re.I)
RE_TIME = re.compile(
    r"\b(?:with\s+)?(?:(prep(?:aration)?|cook(?:ing)?|total)\s+time\s+|ready\s+|in\s+)?"
    r"(under|less than|below|within|in under|at most|max(?:imum)?|<=|<)\s*(\d+)\s*(?:min(?:ute)?s?|mins?)\b", re.I)
RE_DIET = re.compile(r"\b(vegan|vegetarian|healthy|(?:gluten|dairy|egg|nut)[\s-]free|pregnancy[\s-]friendly)\b", re.I)
RE_WITHOUT = re.compile(r"\bwithout\s+([a-z]+)", re.I)
RE_NUMERIC = re.compile(
    r"\b(rating|rating_count|prep_minutes|total_minutes|servings)\s*(?::\s*\[\s*(\d+(?:\.\d+)?)\s+TO\s+(\d+(?:\.\d+)?)\s*\]"
    r"|(>=|<=|>|<)\s*(\d+(?:\.\d+)?))")
RE_FILLER = re.compile(r"\b(recipes?|dishes|ideas?|for me|show me|i want|find)\b", re.I)
RE_SPACES = re.compile(r"\s+")

DOUBLE_FIELDS = {"rating"}
EPS = 1e-9
ALL_FIELDS = "_all"   # placeholder field of the parser, rewritten to all SEARCH_FIELDS
TIE_BREAKER = 0.1     # weight of the non-best fields in a DisjunctionMaxQuery


class LuceneSearcher:
    def __init__(self, index_dir=LUCENE_INDEX_DIR):
        init_lucene()
        from java.nio.file import Paths
        from org.apache.lucene.index import DirectoryReader
        from org.apache.lucene.search import IndexSearcher
        from org.apache.lucene.store import FSDirectory

        self.reader = DirectoryReader.open(FSDirectory.open(Paths.get(index_dir)))
        self.searcher = IndexSearcher(self.reader)  # BM25Similarity by default
        self.analyzer = make_analyzer()

    # --- query building ----------------------------------------------------------
    def range_query(self, field, low=None, high=None):
        from org.apache.lucene.document import IntField, DoubleField
        if field in DOUBLE_FIELDS:
            return DoubleField.newRangeQuery(field, float("-inf") if low is None else low,
                                             float("inf") if high is None else high)
        return IntField.newRangeQuery(field, -2**31 if low is None else int(low),
                                      2**31 - 1 if high is None else int(high))

    def text_query(self, text, fields=None):
        """Lucene query syntax -> Query.

        Default fields: every term / phrase / fuzzy / prefix becomes a DisjunctionMaxQuery over
        SEARCH_FIELDS (the best field counts fully, the others with TIE_BREAKER). A plain sum over
        17 fields would over-reward words repeated in many fields (name, ingredients, wiki
        ingredients, dish, ...): "garlic butter prawns" returned garlic bread before
        "Prawns with garlic butter".
        """
        if fields is None:
            from org.apache.lucene.queryparser.classic import QueryParser
            parser = QueryParser(ALL_FIELDS, self.analyzer)
            try:
                parsed = QueryParser.parse(parser, text)
            except lucene.JavaError:
                parsed = QueryParser.parse(parser, QueryParser.escape(text))
            return self.to_dismax(parsed)
        return self.multi_field_query(text, fields)

    def to_dismax(self, query):
        """Rewrite every '_all:x' leaf query into a DisjunctionMaxQuery over SEARCH_FIELDS."""
        from java.util import ArrayList
        from org.apache.lucene.index import Term
        from org.apache.lucene.search import (BooleanQuery, BoostQuery, DisjunctionMaxQuery, FuzzyQuery,
                                              PhraseQuery, PrefixQuery, TermQuery, WildcardQuery)

        if BooleanQuery.instance_(query):
            bq = BooleanQuery.cast_(query)
            builder = BooleanQuery.Builder()
            builder.setMinimumNumberShouldMatch(bq.getMinimumNumberShouldMatch())
            for clause in bq.clauses():
                builder.add(self.to_dismax(clause.query()), clause.occur())
            return builder.build()
        if BoostQuery.instance_(query):
            bq = BoostQuery.cast_(query)
            return BoostQuery(self.to_dismax(bq.getQuery()), bq.getBoost())

        def per_field(make):
            disjuncts = ArrayList()
            for field, boost in SEARCH_FIELDS.items():
                disjuncts.add(BoostQuery(make(field), boost))
            return DisjunctionMaxQuery(disjuncts, TIE_BREAKER)

        if TermQuery.instance_(query):
            term = TermQuery.cast_(query).getTerm()
            if term.field() == ALL_FIELDS:
                return per_field(lambda f: TermQuery(Term(f, term.text())))
        elif PhraseQuery.instance_(query):
            pq = PhraseQuery.cast_(query)
            terms, positions = list(pq.getTerms()), list(pq.getPositions())
            if terms and terms[0].field() == ALL_FIELDS:
                def phrase(field):
                    builder = PhraseQuery.Builder()
                    builder.setSlop(pq.getSlop())
                    for term, pos in zip(terms, positions):
                        builder.add(Term(field, term.text()), pos)
                    return builder.build()
                return per_field(phrase)
        elif FuzzyQuery.instance_(query):
            fq = FuzzyQuery.cast_(query)
            if fq.getTerm().field() == ALL_FIELDS:
                return per_field(lambda f: FuzzyQuery(Term(f, fq.getTerm().text()), fq.getMaxEdits()))
        elif PrefixQuery.instance_(query):
            prefix = PrefixQuery.cast_(query).getPrefix()
            if prefix.field() == ALL_FIELDS:
                return per_field(lambda f: PrefixQuery(Term(f, prefix.text())))
        elif WildcardQuery.instance_(query):
            term = WildcardQuery.cast_(query).getTerm()
            if term.field() == ALL_FIELDS:
                return per_field(lambda f: WildcardQuery(Term(f, term.text())))
        return query  # explicit field:value queries, ranges, ... stay as they are

    def multi_field_query(self, text, fields):
        from java.util import HashMap
        from java.lang import Float
        from org.apache.lucene.queryparser.classic import MultiFieldQueryParser, QueryParser

        boosts = HashMap()
        for field, boost in fields.items():
            boosts.put(field, Float(boost))
        parser = MultiFieldQueryParser(list(fields), self.analyzer, boosts)
        # in PyLucene the instance method parse() is shadowed by the static overloads
        try:
            return MultiFieldQueryParser.parse(parser, text)
        except lucene.JavaError:
            # unbalanced quotes, brackets, ... -> search the text literally
            return MultiFieldQueryParser.parse(parser, QueryParser.escape(text))

    def understand(self, query):
        """Natural-language query -> (remaining text, filter queries, must-not queries, notes)."""
        from org.apache.lucene.index import Term
        from org.apache.lucene.search import TermQuery

        filters, must_not, notes = [], [], []

        def numeric(m):
            field = m.group(1)
            if m.group(2) is not None:
                low, high = float(m.group(2)), float(m.group(3))
            else:
                op, value = m.group(4), float(m.group(5))
                low = value + (EPS if op == ">" else 0) if op in (">", ">=") else None
                high = value - (EPS if op == "<" else 0) if op in ("<", "<=") else None
            filters.append(self.range_query(field, low, high))
            notes.append(f"{field} in [{low}, {high}]")
            return " "

        def rating(m):
            value = float(m.group(2))
            low = value if "least" in m.group(1).lower() or m.group(1) == ">=" else value + EPS
            filters.append(self.range_query("rating", low, None))
            notes.append(f"rating >= {low:g}")
            return " "

        def cooking_time(m):
            kind = (m.group(1) or "total").lower()
            field = "prep_minutes" if kind.startswith("prep") else "total_minutes"
            filters.append(self.range_query(field, None, int(m.group(3))))
            notes.append(f"{field} <= {m.group(3)}")
            return " "

        def diet(m):
            value = DIETS[re.sub(r"[\s-]+", " ", m.group(1).lower())]
            filters.append(TermQuery(Term("diet", value)))
            notes.append(f"diet = {value}")
            return " "

        def without(m):
            word = m.group(1).lower()
            must_not.append(self.text_query(word, {"ingredients": 1.0, "name": 1.0}))
            notes.append(f"NOT ingredients/name: {word}")
            return " "

        def nationality(m):
            # French -> BBC cuisine "French" OR wiki cuisine "French cuisine" OR dish origin "France"
            # (not wiki categories: a generic article like "Curry" is in categories of many nations)
            adjective = m.group(1).lower()
            countries = DEMONYMS[adjective]
            clauses = [f'cuisine:"{adjective}"', f'wiki_cuisine:"{adjective}"']
            clauses += [f'origin:"{country}"' for country in countries]
            filters.append(self.text_query(" OR ".join(clauses), {"name": 1.0}))
            notes.append(f"{adjective}: cuisine {adjective} OR origin {' / '.join(countries)}")
            return " "

        text = RE_NUMERIC.sub(numeric, query)
        text = RE_RATING.sub(rating, text)
        text = RE_TIME.sub(cooking_time, text)
        text = RE_DIET.sub(diet, text)
        text = RE_WITHOUT.sub(without, text)
        if ":" not in text:  # only for natural language, not for explicit field:value queries
            text = RE_DEMONYM.sub(nationality, text)
        text = RE_SPACES.sub(" ", RE_FILLER.sub(" ", text)).strip()
        return text, filters, must_not, notes

    def build(self, query):
        from org.apache.lucene.search import BooleanQuery, BooleanClause, MatchAllDocsQuery

        text, filters, must_not, notes = self.understand(query)
        builder = BooleanQuery.Builder()
        builder.add(self.text_query(text) if text else MatchAllDocsQuery(), BooleanClause.Occur.MUST)
        for q in filters:
            builder.add(q, BooleanClause.Occur.FILTER)
        for q in must_not:
            builder.add(q, BooleanClause.Occur.MUST_NOT)
        return builder.build(), notes

    def like_dish_query(self, dish):
        """Recipes containing the main ingredients of a Wikipedia dish (found by any of its names).

        Every ingredient is a constant-score SHOULD clause, so the score = number of matched
        ingredients; at least half of them must match.
        """
        from org.apache.lucene.search import BooleanQuery, BooleanClause, ConstantScoreQuery

        hits = self.searcher.search(self.text_query(f'"{dish}"', {"dish_alias": 2.0, "dish": 3.0}), 1)
        if not hits.scoreDocs:
            return None, None
        stored = self.searcher.storedFields().document(hits.scoreDocs[0].doc)
        title, ingredients = stored.get("dish"), list(stored.getValues("dish_ingredients"))
        builder = BooleanQuery.Builder()
        for ingredient in ingredients:
            builder.add(ConstantScoreQuery(self.text_query(f'"{ingredient}"', {"ingredients": 1.0})),
                        BooleanClause.Occur.SHOULD)
        builder.setMinimumNumberShouldMatch(max(1, (len(ingredients) + 1) // 2))
        return builder.build(), f"{title}: {', '.join(ingredients)}"

    # --- searching ---------------------------------------------------------------
    def search(self, query, top=10, like_dish=False):
        from org.apache.lucene.search import Sort, SortField, SortedNumericSortField

        start = time.perf_counter()
        if like_dish:
            lucene_query, info = self.like_dish_query(query)
            if lucene_query is None:
                return {"query": query, "lucene": None, "notes": ["dish not found"], "hits": 0, "results": [], "ms": 0}
            notes = [f"main ingredients of {info}"]
            sort = Sort([SortField.FIELD_SCORE, SortedNumericSortField("rating", SortField.Type.DOUBLE, True)])
            top_docs = self.searcher.search(lucene_query, top, sort, True)
        else:
            lucene_query, notes = self.build(query)
            top_docs = self.searcher.search(lucene_query, top)

        stored_fields = self.searcher.storedFields()
        results = []
        for rank, sd in enumerate(top_docs.scoreDocs, 1):
            d = stored_fields.document(sd.doc)
            results.append({
                "rank": rank,
                "score": round(sd.score, 3),
                "name": d.get("name"),
                "url": d.get("url"),
                "rating": d.get("rating"),
                "total_minutes": d.get("total_minutes"),
                "cuisine": d.get("cuisine"),
                "dish": d.get("dish"),
                "origin": ", ".join(d.getValues("origin")),
            })
        return {
            "query": query,
            "lucene": lucene_query.toString(),
            "notes": notes,
            "hits": top_docs.totalHits.value(),
            "results": results,
            "ms": round((time.perf_counter() - start) * 1000, 1),
        }


def print_results(res, show_query=True):
    if show_query:
        print("lucene:", res["lucene"][:300] if res["lucene"] else "-")
        if res["notes"]:
            print("understood:", "; ".join(res["notes"]))
    print(f"hits: {res['hits']}   time: {res['ms']} ms")
    for r in res["results"]:
        extra = ", ".join(x for x in [
            f"rating {float(r['rating']):.1f}" if r["rating"] else "",
            f"{r['total_minutes']} min" if r["total_minutes"] else "",
            f"wiki: {r['dish']}" if r["dish"] else "",
            r["origin"],
        ] if x)
        print(f"{r['rank']:2}. {r['score']:7.3f}  {r['name']}  ({extra})")
