# BBC Food recipe search + Wikipedia

School project for *Vyhľadávanie informácií* (FIIT STU, 2026). A search engine over
10 068 recipes crawled from [BBC Food](https://www.bbc.co.uk/food), enriched with data from the
English Wikipedia (dish origin, alternative names, main ingredients, cuisine).
BBC Food knows how to cook a dish, Wikipedia knows where it comes from.

The assignment is in [docs/ZADANIE.md](docs/ZADANIE.md).

## Pipeline

```
part 1 (plain Python)
  crawler.py     BBC Food -> data/recipes/*.html            (BFS, 10 068 recipes, 3.5 GB)
  extractor.py   HTML -> data/recipes.tsv                     (REGEX)
  indexer.py     TSV -> data/search_index.json                (own TF index, classic / smoothed idf)

part 2 (Apache Spark + PyLucene, in Docker)
  spark/recipes_extract.py  HTML -> Parquet                    (the same regexes, in parallel)
  spark/wiki_extract.py     enwiki dump (27 GB bz2) -> food articles + aliases   (REGEX)
  spark/join_wiki.py        recipes JOIN Wikipedia -> recipes_enriched
  lucene_index.py           recipes_enriched -> data/lucene_index (PyLucene, BM25)
  lucene_search.py          Boolean / Phrase / Fuzzy / Range / Prefix queries
```

## Running

Part 1 (Python 3.10+, `pip install requests`):

```
python main.py crawl              # resumable crawl
python main.py extract            # recipes.tsv
python main.py index              # search_index.json
python main.py search "chicken curry" --idf smooth
python main.py compare            # classic vs. smoothed idf
python main.py stats
```

Part 2 (Docker). The Wikipedia dump is outside the project, its folder is set in `.env`
(copy `.env.example`):

```
# Wikipedia dump into $VINF_DATA/wiki
curl -O https://dumps.wikimedia.org/enwiki/20261101/enwiki-20261101-pages-articles-multistream.xml.bz2

docker compose up -d                                   # Spark: 1 master + 2 workers, UI http://localhost:8080
bash spark/run.sh recipes_extract.py /app/data/recipes /app/data/spark/recipes
bash spark/run.sh wiki_extract.py /data/wiki/enwiki-20261101-pages-articles-multistream.xml.bz2 /app/data/wiki/full
bash spark/run.sh join_wiki.py /app/data/spark/recipes /app/data/wiki/full /app/data/spark/joined

docker compose run --rm app python main.py lindex
docker compose run --rm app python main.py lsearch "poulet chasseur"
docker compose run --rm app python main.py lsearch "French chicken dishes with mushrooms and wine"
docker compose run --rm app python main.py lsearch --like-dish "chicken chasseur"
docker compose run --rm app python main.py compare-indexes
```

Evaluation of the Wikipedia enrichment:

```
docker compose run --rm app python eval_wiki.py              # coverage: what Wikipedia adds to the recipes
docker compose run --rm app python eval_search.py            # the same queries with / without Wikipedia fields
docker compose run --rm app python eval_search.py --score    # precision@5 from tests/search_judgments.json
docker compose run --rm app python eval_external.py          # P@5 / P@10: our index vs. BBC Food search vs. Google site: and whole web (tests/external_results.json)
```

## Tests

```
python -m unittest test_indexer test_wiki_regex                  # without Docker
docker compose run --rm app python -m unittest test_lucene       # needs the Lucene index
```

`tests/wiki_pages/` contains 25 real pages from the Wikipedia dump used by `test_wiki_regex.py`
(text © Wikipedia contributors, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)).
