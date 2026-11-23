import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

RECIPES_DIR = os.path.join(DATA_DIR, "recipes")
LINKS_FILE = os.path.join(DATA_DIR, "links.txt")
INDEX_FILE = os.path.join(DATA_DIR, "index.txt")
RECIPE_LINKS_FILE = os.path.join(DATA_DIR, "recipe_links.txt")
METADATA_FILE = os.path.join(DATA_DIR, "metadata.jsonl")
SEARCH_INDEX_FILE = os.path.join(DATA_DIR, "search_index.json")

RESOURCES_DIR = os.path.join(BASE_DIR, "resources")
STOPWORDS_FILE = os.path.join(RESOURCES_DIR, "stopwords.txt")
UNITS_FILE = os.path.join(RESOURCES_DIR, "units.txt")
FIELDS_FILE = os.path.join(RESOURCES_DIR, "fields.json")
RECIPES_TSV = os.path.join(DATA_DIR, "recipes.tsv")
