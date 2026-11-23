"""Join keys for matching recipes with Wikipedia: name normalization and n-grams.

Plain Python without Spark (used by join_wiki.py as UDFs, tested in test_wiki_regex.py).
"""
import re
import unicodedata

from indexer import singular  # the same singularization as the part-1 indexer

RE_POSSESSIVE = re.compile(r"['’]s\b")
RE_NON_ALNUM = re.compile(r"[^a-z0-9]+")
RE_PARENS = re.compile(r"\([^)]*\)")
RE_CUISINE_SPLIT = re.compile(r"\s+and\s+|,")
DROP_TOKENS = {"the", "a", "an"}

# BBC cuisine labels that do not follow the "<X> cuisine" pattern on Wikipedia
CUISINE_FIXES = {"east european": "eastern european"}


def normalize(text):
    """'Hunter's Chickens (dish)' -> 'hunter chicken'."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = RE_PARENS.sub(" ", text)
    text = RE_POSSESSIVE.sub("", text)
    tokens = [singular(t) for t in RE_NON_ALNUM.sub(" ", text).split() if t not in DROP_TOKENS]
    return " ".join(tokens)


def ngrams(text):
    """Contiguous n-grams of the dish part of the name: (n-gram, length, ends_at_head).

    Only the part before "with" is used - the rest are sides and ingredients
    ("Sea bass fillet with ROSEMARY" must not become the dish Rosemary).
    The head is the last word of that part - in English dish names it is the dish
    type: "Squash and sweet potato QUESADILLA", "Thai basil fried RICE with chicken".
    """
    tokens = normalize(text).split()
    main = tokens[:tokens.index("with", 1)] if "with" in tokens[1:] else tokens
    head = len(main) - 1
    return [
        (" ".join(main[i:j]), j - i, j - 1 == head)
        for i in range(len(main))
        for j in range(i + 1, len(main) + 1)
    ]


def cuisine_keys(cuisine):
    """'Thai and South-East Asian' -> ['thai cuisine', 'south east asian cuisine', 'southeast asian cuisine']."""
    keys = []
    for part in RE_CUISINE_SPLIT.split(cuisine or ""):
        part = normalize(part)
        part = CUISINE_FIXES.get(part, part)
        if part:
            keys.append(part + " cuisine")
            keys.append(part.replace("south east", "southeast").replace("north east", "northeast") + " cuisine")
    return list(dict.fromkeys(keys))
