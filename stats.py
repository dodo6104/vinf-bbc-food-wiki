"""Statistics of the crawl, the downloaded data and the index (Markdown tables)."""
import os
import csv
import json
from collections import Counter

from config import (RECIPES_DIR, LINKS_FILE, INDEX_FILE, RECIPE_LINKS_FILE,
                    METADATA_FILE, RECIPES_TSV, SEARCH_INDEX_FILE)


def mb(size):
    return f"{size / 1024 / 1024:,.1f} MB"


def count_lines(path):
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def row(label, value):
    print(f"| {label} | {value} |")


def crawl_stats():
    print("\n## Crawl\n")
    print("| | |\n|---|---|")
    with open(INDEX_FILE) as f:
        row("processed links", f"{int(f.read().strip() or 0):,}")
    row("links in the frontier", f"{count_lines(LINKS_FILE):,}")
    row("recipe links found", f"{count_lines(RECIPE_LINKS_FILE):,}")

    if not os.path.exists(METADATA_FILE):
        return
    status = Counter()
    elapsed, size, recipes = [], 0, 0
    first = last = None
    with open(METADATA_FILE, encoding="utf-8") as f:
        for line in f:
            m = json.loads(line)
            status[m.get("status", "connection error")] += 1
            if m.get("status") == 200:
                elapsed.append(m["elapsed_ms"])
                size += m["size_bytes"]
                recipes += bool(m.get("is_recipe"))
            if m.get("fetched_at"):
                first = first or m["fetched_at"]
                last = m["fetched_at"]

    row("logged requests (metadata.jsonl)", f"{sum(status.values()):,}")
    for code, n in sorted(status.items(), key=lambda x: str(x[0])):
        row(f"status {code}", f"{n:,}")
    row("of which downloaded recipes", f"{recipes:,}")
    row("downloaded data", mb(size))
    row("average response time", f"{sum(elapsed) / len(elapsed):,.0f} ms")
    row("period", f"{first} to {last}")


def disk_stats():
    print("\n## Disk\n")
    print("| | |\n|---|---|")
    files = [f for f in os.listdir(RECIPES_DIR) if f.endswith(".html")]
    sizes = [os.path.getsize(os.path.join(RECIPES_DIR, f)) for f in files]
    row("recipe HTML files", f"{len(files):,}")
    row("size of recipe HTML", mb(sum(sizes)))
    row("average recipe size", f"{sum(sizes) / len(sizes) / 1024:,.0f} kB")
    for name, path in [("recipes.tsv", RECIPES_TSV), ("search_index.json", SEARCH_INDEX_FILE),
                       ("links.txt", LINKS_FILE), ("metadata.jsonl", METADATA_FILE)]:
        if os.path.exists(path):
            row(name, mb(os.path.getsize(path)))


def relevance_stats():
    print("\n## Relevance\n")
    csv.field_size_limit(2**31 - 1)
    with open(RECIPES_TSV, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))

    relevant = sum(1 for r in rows if r["name"] and r["ingredients"] and r["instructions"])
    print("| | |\n|---|---|")
    row("recipes in TSV", f"{len(rows):,}")
    row("relevant (name + ingredients + method)", f"{relevant:,} ({relevant / len(rows):.1%})")

    print("\n| field | filled |\n|---|---|")
    for field in rows[0]:
        filled = sum(1 for r in rows if r[field])
        print(f"| {field} | {filled:,} ({filled / len(rows):.1%}) |")


def index_stats():
    if not os.path.exists(SEARCH_INDEX_FILE):
        return
    with open(SEARCH_INDEX_FILE, encoding="utf-8") as f:
        data = json.load(f)
    print("\n## Index\n")
    print("| | |\n|---|---|")
    row("documents", f"{data['N']:,}")
    row("terms in the dictionary", f"{len(data['index']):,}")
    row("tokens", f"{sum(data['doc_len']):,}")
    row("postings", f"{sum(len(p) for p in data['index'].values()):,}")
    row("average document length", f"{sum(data['doc_len']) / data['N']:,.0f} tokens")


def stats():
    print("# Statistics")
    crawl_stats()
    disk_stats()
    relevance_stats()
    index_stats()


if __name__ == "__main__":
    stats()
