"""Paths shared by all scripts."""
import os

# data/ next to the scripts, regardless of where they are started from
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

RECIPES_DIR = os.path.join(DATA_DIR, "recipes")     # downloaded recipe HTML
LINKS_FILE = os.path.join(DATA_DIR, "links.txt")    # all found links (crawl frontier), one per line
INDEX_FILE = os.path.join(DATA_DIR, "index.txt")    # how many links are already processed
RECIPE_LINKS_FILE = os.path.join(DATA_DIR, "recipe_links.txt")  # recipe links only
METADATA_FILE = os.path.join(DATA_DIR, "metadata.jsonl")  # metadata of every request, one JSON per line
SEARCH_INDEX_FILE = os.path.join(DATA_DIR, "search_index.json")  # inverted index from indexer.py

# indexer settings
RESOURCES_DIR = os.path.join(BASE_DIR, "resources")
STOPWORDS_FILE = os.path.join(RESOURCES_DIR, "stopwords.txt")  # one word per line
UNITS_FILE = os.path.join(RESOURCES_DIR, "units.txt")          # units that are dropped
FIELDS_FILE = os.path.join(RESOURCES_DIR, "fields.json")       # indexed fields, weight, numbers
RECIPES_TSV = os.path.join(DATA_DIR, "recipes.tsv")  # extractor output, tab separated
