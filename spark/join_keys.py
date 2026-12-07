import re
import unicodedata

from indexer import singular

RE_POSSESSIVE = re.compile(r"['’]s\b")
RE_NON_ALNUM = re.compile(r"[^a-z0-9]+")
RE_PARENS = re.compile(r"\([^)]*\)")
RE_CUISINE_SPLIT = re.compile(r"\s+and\s+|,")
DROP_TOKENS = {"the", "a", "an"}
CUT_WORDS = ("with", "for")

CUISINE_FIXES = {"east european": "eastern european"}

INGREDIENT_FIXES = {
    "cocoa": "cocoa bean",
    "whipping cream": "cream",
    "mince": None,
    "pudding rice": None,
}


def normalize(text):
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = RE_PARENS.sub(" ", text)
    text = RE_POSSESSIVE.sub("", text)
    tokens = [singular(t) for t in RE_NON_ALNUM.sub(" ", text).split() if t not in DROP_TOKENS]
    return " ".join(tokens)


def ngrams(text):
    tokens = normalize(text).split()
    main = tokens
    for word in CUT_WORDS:
        if word in main[1:]:
            main = main[:main.index(word, 1)]
    head = len(main) - 1
    return [
        (" ".join(main[i:j]), j - i, j - 1 == head)
        for i in range(len(main))
        for j in range(i + 1, len(main) + 1)
    ]


def ingredient_key(ingredient_id):
    key = normalize((ingredient_id or "").replace("_", " "))
    return INGREDIENT_FIXES.get(key, key)


def cuisine_keys(cuisine):
    keys = []
    for part in RE_CUISINE_SPLIT.split(cuisine or ""):
        part = normalize(part)
        part = CUISINE_FIXES.get(part, part)
        if part:
            keys.append(part + " cuisine")
            keys.append(part.replace("south east", "southeast").replace("north east", "northeast") + " cuisine")
    return list(dict.fromkeys(keys))
