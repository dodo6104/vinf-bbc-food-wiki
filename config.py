import os

# priecinok data/ vedla skriptov, nezavisle od toho, odkial ich spustis
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

RECIPES_DIR = os.path.join(DATA_DIR, "recipes")     # stiahnute HTML receptov
LINKS_FILE = os.path.join(DATA_DIR, "links.txt")    # vsetky najdene linky, jeden na riadok
INDEX_FILE = os.path.join(DATA_DIR, "index.txt")    # kolko liniek uz je vybavenych
RECIPE_LINKS_FILE = os.path.join(DATA_DIR, "recipe_links.txt")  # iba linky na recepty
METADATA_FILE = os.path.join(DATA_DIR, "metadata.jsonl")  # metadata kazdeho requestu, jeden JSON na riadok
SEARCH_INDEX_FILE = os.path.join(DATA_DIR, "search_index.json")  # invertovany index z indexer.py

# nastavenia indexera
RESOURCES_DIR = os.path.join(BASE_DIR, "resources")
STOPWORDS_FILE = os.path.join(RESOURCES_DIR, "stopwords.txt")  # jedno slovo na riadok
UNITS_FILE = os.path.join(RESOURCES_DIR, "units.txt")          # jednotky, ktore sa zahadzuju
FIELDS_FILE = os.path.join(RESOURCES_DIR, "fields.json")       # indexovane polia, vaha, cisla
RECIPES_TSV = os.path.join(DATA_DIR, "recipes.tsv")  # vystup z extractora, oddelovac tabulator