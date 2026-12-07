import os
import sys
import json

from config import DATA_DIR
from lucene_search import LuceneSearcher

# evaluation queries (consultation 5): each combines Wikipedia (origin, other dish names)
# with a condition only a structured index understands (diet, exclusion, rating, ingredient)
QUERIES = [
    "slow cooker poulet chasseur",
    "French chicken dishes with mushrooms and wine without cream",
    "vegan Spanish cold soup",
    "dairy-free Scottish soup",
    "gluten-free Italian dessert",
    "vegetarian Greek dessert",
    "makhani chicken rated above 4",
    "vegetarian melanzane alla parmigiana",
    "vegetarian Japanese noodle dishes",
    "Indian vegetarian curry with chickpeas without coconut",
]

# first query set (consultation 4, P@5 with / without Wikipedia fields)
QUERIES_K4 = [
    "poulet chasseur",
    "French chicken dishes with mushrooms and wine",
    "Spanish cold soup",
    "Scottish soup",
    "Italian dessert",
    "Greek dessert",
    "makhani chicken",
    "melanzane alla parmigiana",
    "Japanese noodle dishes",
    "Indian vegetarian curry",
    "chicken curry",
    "garlic butter prawns",
    "chocolate cake without eggs",
    "pulled pork",
]

JUDGMENTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "search_judgments.json")
TOP = 5
CUTOFFS = (5, 10)


def run():
    out = {}
    for use_wiki in (False, True):
        searcher = LuceneSearcher(use_wiki=use_wiki)
        key = "with_wiki" if use_wiki else "bbc_only"
        out[key] = {}
        for q in QUERIES:
            res = searcher.search(q, max(CUTOFFS), recipes_only=True)
            out[key][q] = [
                {"name": r["name"], "dish": r["dish"], "origin": r["origin"], "cuisine": r["cuisine"]}
                for r in res["results"]
            ]
    with open(os.path.join(DATA_DIR, "eval_search_results.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    for q in QUERIES:
        print("=" * 100)
        print("QUERY:", q)
        for key in ("bbc_only", "with_wiki"):
            print(f"  [{key}]")
            for r in out[key][q]:
                print(f"     {r['name']}  | dish={r['dish']} | origin={r['origin']} | cuisine={r['cuisine']}")
    return out


def precision(names, relevant, k):
    return sum(relevant.get(n, 0) for n in names[:k]) / k


def score():
    with open(os.path.join(DATA_DIR, "eval_search_results.json"), encoding="utf-8") as f:
        out = json.load(f)
    with open(JUDGMENTS_FILE, encoding="utf-8") as f:
        judgments = json.load(f)
    columns = [(key, k) for k in CUTOFFS for key in ("bbc_only", "with_wiki")]
    table = []
    for q in QUERIES:
        row = {"query": q}
        for key, k in columns:
            row[(key, k)] = precision([r["name"] for r in out[key][q]], judgments.get(q, {}), k)
        table.append(row)
    header = "".join(f"{f'P@{k} ' + ('BBC only' if key == 'bbc_only' else 'with wiki'):>18}" for key, k in columns)
    print(f"{'query':<48}{header}")
    for row in table:
        print(f"{row['query']:<48}" + "".join(f"{row[c]:>18.2f}" for c in columns))
    for label, rows in (("wiki queries", table[:10]), ("control queries", table[10:]), ("all", table)):
        if not rows:
            continue
        print(f"{'mean ' + label:<48}" + "".join(f"{sum(r[c] for r in rows) / len(rows):>18.2f}" for c in columns))
    return table


if __name__ == "__main__":
    score() if "--score" in sys.argv else run()
