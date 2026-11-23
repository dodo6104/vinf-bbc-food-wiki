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
    sub.add_parser("compare")
    sub.add_parser("stats")

    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--idf", choices=["classic", "prob"], default="classic")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--max-time", type=int, help="max. celkovy cas v minutach")
    p.add_argument("--serves", type=int, help="pocet porcii")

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
        compare(load_index())
    elif args.command == "stats":
        stats()
    elif args.command == "all":
        crawl(args.max_pages)
        build_tsv()
        build_index()
    else:
        parser.print_help()


if __name__ == "__main__":
    sys.exit(main())
