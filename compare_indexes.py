"""Old index (part 1, own TF index + idf) vs. new PyLucene index (BM25 + Wikipedia fields).

    docker compose run --rm app python main.py compare-indexes

Prints the top results of both indexes for the same queries and the time per query,
and saves everything to data/compare_indexes.json.
"""
import os
import json
import time

from config import DATA_DIR
from indexer import load_index, search as old_search
from lucene_search import LuceneSearcher

# the 5 question/answer pairs from part 1 + queries from the idf comparison + Lucene query types
QUERIES = [
    "Slow cooker chicken dishes rated above 4",
    "Slow cooker chicken dishes with prep time under 20 minutes",
    "French chicken dishes with mushrooms and wine",
    "poulet chasseur",
    "chicken chasseur",            # used with --like-dish (main ingredients from Wikipedia)
    "chocolate cake without eggs",
    "vegan pasta",
    "garlic butter prawns",
    "mary berry scones",
    "chiken currry",               # typo: the old index has no fuzzy matching
]
LIKE_DISH = {"chicken chasseur"}


def compare_indexes(queries=QUERIES, top=5, out_path=os.path.join(DATA_DIR, "compare_indexes.json")):
    t0 = time.perf_counter()
    old = load_index()
    old_load_ms = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    new = LuceneSearcher()
    new_load_ms = (time.perf_counter() - t0) * 1000

    report = {"old_load_ms": round(old_load_ms), "new_load_ms": round(new_load_ms), "queries": []}
    for query in queries:
        row = {"query": query}
        for method in ("classic", "smooth"):
            t0 = time.perf_counter()
            hits = old_search(old, query, method, top)
            row[f"old_{method}_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            row[f"old_{method}"] = [old["docs"][doc_id]["name"] for _, doc_id in hits]

        lucene_query = query
        if query in LIKE_DISH:
            res = new.search(query, top, like_dish=True)
            lucene_query = f"--like-dish {query}"
        else:
            # Lucene syntax for the typo query, to show fuzzy matching
            res = new.search("chiken~ currry~" if query == "chiken currry" else query, top)
            if query == "chiken currry":
                lucene_query = "chiken~ currry~"
        row["lucene_query"] = lucene_query
        row["lucene_notes"] = res["notes"]
        row["lucene_ms"] = res["ms"]
        row["lucene_hits"] = res["hits"]
        row["lucene"] = [
            r["name"] + (f"  [wiki: {r['dish']}]" if r["dish"] else "") for r in res["results"]
        ]
        report["queries"].append(row)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print(f"load: old index {report['old_load_ms']} ms (JSON), Lucene {report['new_load_ms']} ms")
    for row in report["queries"]:
        print("=" * 110)
        print(f"QUERY: {row['query']}    (Lucene: {row['lucene_query']})")
        if row["lucene_notes"]:
            print("Lucene understood:", "; ".join(row["lucene_notes"]))
        print(f"time: old classic {row['old_classic_ms']} ms, old smooth {row['old_smooth_ms']} ms, "
              f"Lucene {row['lucene_ms']} ms ({row['lucene_hits']} hits)")
        print(f"{'#':<3}{'old (classic idf)':<42}{'Lucene (BM25 + Wikipedia)':<60}")
        for i in range(top):
            left = row["old_classic"][i] if i < len(row["old_classic"]) else ""
            right = row["lucene"][i] if i < len(row["lucene"]) else ""
            print(f"{i + 1:<3}{left[:40]:<42}{right[:75]}")
    print(f"\nsaved: {out_path}")
