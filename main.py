"""Command line entry point: crawl, extract, index and search (part 1 and part 2)."""
import sys
import argparse

from crawler import crawl
from extractor import build_tsv
from indexer import build_index, load_index, search, print_results, compare
from stats import stats


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")

    for name in ("crawl", "all"):
        p = sub.add_parser(name)
        p.add_argument("max_pages", type=int, nargs="?")
    sub.add_parser("extract")
    sub.add_parser("index")
    p = sub.add_parser("compare")
    p.add_argument("--methods", nargs=2, choices=["classic", "prob", "smooth"], default=["classic", "smooth"])
    sub.add_parser("stats")

    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--idf", choices=["classic", "prob", "smooth"], default="classic")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--max-time", type=int, help="max. total time in minutes")
    p.add_argument("--serves", type=int, help="number of servings")

    # part 2: PyLucene index (run inside the app container, see docker-compose.yml)
    sub.add_parser("lindex", help="build the PyLucene index from data/spark/joined/recipes_enriched")
    p = sub.add_parser("lsearch", help="search the PyLucene index")
    p.add_argument("query")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--like-dish", action="store_true",
                   help="recipes with the main ingredients of the Wikipedia dish named in the query")
    sub.add_parser("compare-indexes", help="old index vs. PyLucene index on the same queries")

    args = parser.parse_args()

    if args.command == "crawl":
        crawl(args.max_pages)
    elif args.command == "extract":
        build_tsv()
    elif args.command == "index":
        build_index()
    elif args.command == "search":
        data = load_index()
        print_results(data, search(data, args.query, args.idf, args.top, args.max_time, args.serves))
    elif args.command == "compare":
        compare(load_index(), methods=args.methods)
    elif args.command == "stats":
        stats()
    elif args.command == "all":
        crawl(args.max_pages)
        build_tsv()
        build_index()
    elif args.command == "lindex":
        from lucene_index import build_lucene_index
        build_lucene_index()
    elif args.command == "lsearch":
        from lucene_search import LuceneSearcher, print_results as print_lucene_results
        print_lucene_results(LuceneSearcher().search(args.query, args.top, args.like_dish))
    elif args.command == "compare-indexes":
        from compare_indexes import compare_indexes
        compare_indexes()
    else:
        parser.print_help()


if __name__ == "__main__":
    sys.exit(main())
