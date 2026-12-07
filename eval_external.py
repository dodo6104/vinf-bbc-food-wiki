import os
import json

from config import DATA_DIR
from eval_search import QUERIES, JUDGMENTS_FILE, CUTOFFS, precision
from indexer import load_index, search as old_search

EXTERNAL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "external_results.json")


def main():
    with open(JUDGMENTS_FILE, encoding="utf-8") as f:
        judgments = json.load(f)
    with open(EXTERNAL_FILE, encoding="utf-8") as f:
        external = json.load(f)
    with open(os.path.join(DATA_DIR, "eval_search_results.json"), encoding="utf-8") as f:
        ours = json.load(f)

    # own TF-IDF index from part 1 (python main.py search, classic idf)
    old = load_index()
    systems = {
        "our index": {q: [r["name"] for r in ours["with_wiki"][q]] for q in QUERIES},
        "our index, BBC fields only": {q: [r["name"] for r in ours["bbc_only"][q]] for q in QUERIES},
        "old index (part 1)": {q: [old["docs"][d]["name"] for _, d in old_search(old, q, "classic", max(CUTOFFS))]
                               for q in QUERIES},
        "BBC Food search": external["bbc"],
        "Google (site:bbc.co.uk/food/recipes)": external["google"],
    }
    # Google over the whole web has a different corpus; its results are judged in external_results.json
    web = external["google_web"]
    # the same title can come from several sites ("Poulet chasseur" on Wikipedia and on recipe sites)
    systems["Google (whole web)"] = {q: [f"{t} ({site})" for t, site, _ in web[q]] for q in QUERIES}
    relevance = {n: judgments for n in systems}
    relevance["Google (whole web)"] = {q: {f"{t} ({site})": rel for t, site, rel in web[q]} for q in QUERIES}
    report = {"per_query": {}, "summary": {}, "bbc_total": external["bbc_total"]}
    for k in CUTOFFS:
        table = {name: {q: precision(results[q], relevance[name][q], k) for q in QUERIES} for name, results in systems.items()}
        report["per_query"][f"P@{k}"] = table
        print(f"\n=== P@{k}")
        print(f"{'query':<46}" + "".join(f"{n[:16]:>18}" for n in systems))
        for q in QUERIES:
            print(f"{q:<46}" + "".join(f"{table[n][q]:>18.2f}" for n in systems))
        summary = {}
        for label, part in (("wiki queries", QUERIES[:10]), ("control queries", QUERIES[10:]), ("all", QUERIES)):
            if not part:
                continue
            summary[label] = {n: round(sum(table[n][q] for q in part) / len(part), 2) for n in systems}
            print(f"{'mean ' + label:<46}" + "".join(f"{summary[label][n]:>18.2f}" for n in systems))
        report["summary"][f"P@{k}"] = summary
    returned = {n: sum(min(len(systems[n][q]), max(CUTOFFS)) for q in QUERIES) for n in systems}
    print(f"\nresults returned (max {max(CUTOFFS)} per query):", returned)
    report["returned"] = returned

    with open(os.path.join(DATA_DIR, "eval_external.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
