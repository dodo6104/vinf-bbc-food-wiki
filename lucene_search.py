import os
import re
import json
import time

import lucene

from config import RESOURCES_DIR
from lucene_index import init_lucene, make_analyzer, LUCENE_INDEX_DIR, SEARCH_FIELDS, BBC_FIELDS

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
ALL_FIELDS = "_all"
TIE_BREAKER = 0.1

PHRASE_FIELDS = {"name": 3.0, "dish_alias": 2.5, "dish": 2.0, "keywords": 1.5, "description": 1.0,
                 "article_title": 3.0, "article_alias": 2.5}
PHRASE_SLOP = 2
PHRASE_BOOST = 1.0
RE_QUERY_SYNTAX = re.compile(r'["():~*\[\]^{}]|\b(?:AND|OR|NOT)\b')


class LuceneSearcher:
    def __init__(self, index_dir=LUCENE_INDEX_DIR, use_wiki=True):
        init_lucene()
        self.use_wiki = use_wiki
        self.fields = SEARCH_FIELDS if use_wiki else {f: b for f, b in SEARCH_FIELDS.items() if f in BBC_FIELDS}
        from java.nio.file import Paths
        from org.apache.lucene.index import DirectoryReader
        from org.apache.lucene.search import IndexSearcher
        from org.apache.lucene.store import FSDirectory

        self.reader = DirectoryReader.open(FSDirectory.open(Paths.get(index_dir)))
        self.searcher = IndexSearcher(self.reader)
        self.analyzer = make_analyzer()

    def range_query(self, field, low=None, high=None):
        from org.apache.lucene.document import IntField, DoubleField
        if field in DOUBLE_FIELDS:
            return DoubleField.newRangeQuery(field, float("-inf") if low is None else low,
                                             float("inf") if high is None else high)
        return IntField.newRangeQuery(field, -2**31 if low is None else int(low),
                                      2**31 - 1 if high is None else int(high))

    def text_query(self, text, fields=None):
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
            for field, boost in self.fields.items():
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
        return query

    def multi_field_query(self, text, fields):
        from java.util import HashMap
        from java.lang import Float
        from org.apache.lucene.queryparser.classic import MultiFieldQueryParser, QueryParser

        boosts = HashMap()
        for field, boost in fields.items():
            boosts.put(field, Float(boost))
        parser = MultiFieldQueryParser(list(fields), self.analyzer, boosts)
        try:
            return MultiFieldQueryParser.parse(parser, text)
        except lucene.JavaError:
            return MultiFieldQueryParser.parse(parser, QueryParser.escape(text))

    def understand(self, query):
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
            adjective = m.group(1).lower()
            countries = DEMONYMS[adjective] if self.use_wiki else []
            clauses = [f'cuisine:"{adjective}"']
            if self.use_wiki:
                clauses.append(f'wiki_cuisine:"{adjective}"')
            clauses += [f'origin_exact:"{country}"' for country in countries]
            filters.append(self.text_query(" OR ".join(clauses), {"name": 1.0}))
            notes.append(f"{adjective}: cuisine {adjective}" + (f" OR origin {' / '.join(countries)}" if countries else ""))
            return " "

        text = RE_NUMERIC.sub(numeric, query)
        text = RE_RATING.sub(rating, text)
        text = RE_TIME.sub(cooking_time, text)
        text = RE_DIET.sub(diet, text)
        text = RE_WITHOUT.sub(without, text)
        if ":" not in text and self.use_wiki:
            text = RE_DEMONYM.sub(nationality, text)
        text = RE_SPACES.sub(" ", RE_FILLER.sub(" ", text)).strip()
        return text, filters, must_not, notes

    def analyze(self, text):
        from org.apache.lucene.analysis.tokenattributes import CharTermAttribute, PositionIncrementAttribute
        stream = self.analyzer.tokenStream("name", text)
        term = stream.addAttribute(CharTermAttribute.class_)
        increment = stream.addAttribute(PositionIncrementAttribute.class_)
        stream.reset()
        tokens, position = [], -1
        while stream.incrementToken():
            position += increment.getPositionIncrement()
            tokens.append((term.toString(), position))
        stream.end()
        stream.close()
        return tokens

    def phrase_bonus(self, text):
        from java.util import ArrayList
        from org.apache.lucene.index import Term
        from org.apache.lucene.search import BoostQuery, DisjunctionMaxQuery, PhraseQuery

        if RE_QUERY_SYNTAX.search(text):
            return None
        tokens = self.analyze(text)
        if len(tokens) < 2:
            return None
        disjuncts = ArrayList()
        for field, boost in PHRASE_FIELDS.items():
            if field not in self.fields:
                continue
            builder = PhraseQuery.Builder()
            builder.setSlop(PHRASE_SLOP)
            for word, position in tokens:
                builder.add(Term(field, word), position - tokens[0][1])
            disjuncts.add(BoostQuery(builder.build(), boost))
        return BoostQuery(DisjunctionMaxQuery(disjuncts, TIE_BREAKER), PHRASE_BOOST)

    def build(self, query, recipes_only=False):
        from org.apache.lucene.index import Term
        from org.apache.lucene.search import BooleanQuery, BooleanClause, MatchAllDocsQuery, TermQuery

        text, filters, must_not, notes = self.understand(query)
        builder = BooleanQuery.Builder()
        builder.add(self.text_query(text) if text else MatchAllDocsQuery(), BooleanClause.Occur.MUST)
        bonus = self.phrase_bonus(text) if text else None
        if bonus is not None:
            builder.add(bonus, BooleanClause.Occur.SHOULD)
        for q in filters:
            builder.add(q, BooleanClause.Occur.FILTER)
        for q in must_not:
            builder.add(q, BooleanClause.Occur.MUST_NOT)
        if recipes_only or must_not:
            builder.add(TermQuery(Term("type", "recipe")), BooleanClause.Occur.FILTER)
        return builder.build(), notes

    def boosted(self, query):
        from org.apache.lucene.search import DoubleValuesSource
        from org.apache.lucene.queries.function import FunctionScoreQuery
        return FunctionScoreQuery.boostByValue(query, DoubleValuesSource.fromDoubleField("boost"))

    def like_dish_query(self, dish):
        from org.apache.lucene.search import BooleanQuery, BooleanClause, ConstantScoreQuery

        fields = {"dish_alias": 2.0, "dish": 3.0, "article_alias": 2.0, "article_title": 3.0}
        hits = self.searcher.search(self.boosted(self.text_query(f'"{dish}"', fields)), 1)
        if not hits.scoreDocs:
            return None, None
        stored = self.searcher.storedFields().document(hits.scoreDocs[0].doc)
        title = stored.get("dish") or stored.get("article_title")
        ingredients = list(stored.getValues("dish_ingredients")) or list(stored.getValues("article_ingredients"))
        builder = BooleanQuery.Builder()
        for ingredient in ingredients:
            builder.add(ConstantScoreQuery(self.text_query(f'"{ingredient}"', {"ingredients": 1.0})),
                        BooleanClause.Occur.SHOULD)
        builder.setMinimumNumberShouldMatch(max(1, (len(ingredients) + 1) // 2))
        return builder.build(), f"{title}: {', '.join(ingredients)}"

    def search(self, query, top=10, like_dish=False, recipes_only=False):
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
            lucene_query, notes = self.build(query, recipes_only)
            top_docs = self.searcher.search(self.boosted(lucene_query), top)

        stored_fields = self.searcher.storedFields()
        results = []
        for rank, sd in enumerate(top_docs.scoreDocs, 1):
            d = stored_fields.document(sd.doc)
            results.append({
                "rank": rank,
                "score": round(sd.score, 3),
                "type": d.get("type"),
                "name": d.get("name") or d.get("article_title"),
                "url": d.get("url"),
                "rating": d.get("rating"),
                "total_minutes": d.get("total_minutes"),
                "cuisine": d.get("cuisine"),
                "dish": d.get("dish"),
                "origin": ", ".join(list(d.getValues("origin")) or list(d.getValues("article_origin"))),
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
            f"wiki: {r['dish']}" if r["dish"] and r["type"] == "recipe" else "",
            r["origin"],
        ] if x)
        label = "[wiki] " if r["type"] == "wiki" else ""
        print(f"{r['rank']:2}. {r['score']:7.3f}  {label}{r['name']}  ({extra})")
