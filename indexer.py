"""Own inverted index (part 1): term -> [[doc_id, tf], ...] + document lengths.

Built once from data/recipes.tsv into data/search_index.json and only loaded for searching.
Score: sum over query terms of tf(t, d) / doc_len(d) * idf(t), with three idf variants.
"""
import re
import csv
import json
import math
import time
import unicodedata
from collections import Counter

from config import RECIPES_TSV, SEARCH_INDEX_FILE, STOPWORDS_FILE, UNITS_FILE, FIELDS_FILE


def load_words(path):
    with open(path, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip() and not line.startswith("#")]


def load_fields(path):
    with open(path, encoding="utf-8") as f:
        return {name: (cfg["weight"], cfg["keep_numbers"]) for name, cfg in json.load(f).items()}


FIELDS = load_fields(FIELDS_FILE)
STOPWORDS = set(load_words(STOPWORDS_FILE))
UNITS = load_words(UNITS_FILE)

RE_UNIT = re.compile(r'^\d*(?:' + "|".join(map(re.escape, UNITS)) + r')$')
RE_WITHOUT = re.compile(r"\bwithout\s+([a-z]+)")
RE_FREE = re.compile(r"(?<![\w'])([a-z]+)[\s-]+free\b")
RE_WORD = re.compile(r"[a-z0-9_]+(?:'[a-z]+)*")
RE_DIGIT = re.compile(r'\d')
RE_DURATION = re.compile(r'^PT(?:(\d+)H)?(?:(\d+)M)?')
RE_NUMBER = re.compile(r'\d+')


def strip_accents(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def singular(word):
    """Simple English plural -> singular (berries -> berry, tomatoes -> tomato, eggs -> egg)."""
    if len(word) <= 3 or not word.isalpha():
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("ie"):
        return word[:-2] + "y"
    if word.endswith("oes"):
        return word[:-2]
    if word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def join_free(m):
    return m.group(0) if m.group(1) in STOPWORDS else m.group(1) + "_free"


def tokenize(text, keep_numbers=True):
    """Text -> terms: no accents, lowercase, "without X" / "X-free" -> x_free,
    no stopwords and units, singular forms."""
    text = strip_accents(text).lower().replace("’", "'").replace("‘", "'")
    text = RE_WITHOUT.sub(r"\1 free", text.replace("_", " "))
    text = RE_FREE.sub(join_free, text)

    tokens = []
    for t in RE_WORD.findall(text):
        if t.endswith("'s"):
            t = t[:-2]
        if t in STOPWORDS or RE_UNIT.match(t):
            continue
        t = t.replace("'", "")
        if not keep_numbers and RE_DIGIT.search(t):
            continue
        t = "_".join(singular(p) for p in t.split("_"))
        if len(t) > 1:
            tokens.append(t)
    return tokens


def document_tokens(row):
    # a field with weight w is repeated w times (name has weight 3)
    tokens = []
    for field, (weight, keep_numbers) in FIELDS.items():
        tokens += tokenize(row.get(field, ""), keep_numbers) * weight
    return tokens


def minutes(duration):
    """ISO 8601 duration PT1H30M -> 90 (None if missing)."""
    m = RE_DURATION.match(duration or "")
    if not m or not any(m.groups()):
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def build_index(tsv_path=RECIPES_TSV, index_path=SEARCH_INDEX_FILE):
    start = time.time()
    csv.field_size_limit(2**31 - 1)

    index = {}
    docs = []
    doc_len = []
    with open(tsv_path, encoding="utf-8", newline="") as f:
        for doc_id, row in enumerate(csv.DictReader(f, delimiter="\t")):
            tf = Counter(document_tokens(row))
            for term, count in tf.items():
                index.setdefault(term, []).append([doc_id, count])
            doc_len.append(sum(tf.values()))

            prep, cook = minutes(row["prep_time"]), minutes(row["cook_time"])
            servings = RE_NUMBER.search(row["servings"])
            docs.append({
                "url": row["url"],
                "name": row["name"],
                "total_time": prep + cook if prep is not None and cook is not None else None,
                "servings": int(servings.group()) if servings else None,
            })

    data = {"N": len(docs), "docs": docs, "doc_len": doc_len, "index": index}
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))

    print("documents:", len(docs))
    print("terms in the dictionary:", len(index))
    print("tokens:", sum(doc_len))
    print("postings:", sum(len(p) for p in index.values()))
    print(f"time: {time.time() - start:.1f} s")
    print("index saved:", index_path)


def load_index(index_path=SEARCH_INDEX_FILE):
    with open(index_path, encoding="utf-8") as f:
        return json.load(f)


def idf_classic(N, df):
    return math.log(N / df)


def idf_prob(N, df):
    # probabilistic (Robertson-Sparck Jones) idf, 0 for terms in more than half of the documents
    return max(0.0, math.log((N - df + 0.5) / (df + 0.5)))


def idf_smooth(N, df):
    # smoothed idf: strictly positive, so even a term in every document keeps a small weight
    # (replaces probabilistic idf, which is not allowed as one of the two required methods)
    return math.log(1 + N / df)


IDF = {"classic": idf_classic, "prob": idf_prob, "smooth": idf_smooth}


def search(data, query, method="classic", top=10, max_time=None, serves=None):
    """Ranked search -> [(score, doc_id), ...]; optional filters on total time and servings."""
    N, index, doc_len, docs = data["N"], data["index"], data["doc_len"], data["docs"]
    idf = IDF[method]

    scores = Counter()
    for term, qtf in Counter(tokenize(query)).items():
        postings = index.get(term)
        if not postings:
            continue
        w = idf(N, len(postings)) * qtf
        for doc_id, tf in postings:
            scores[doc_id] += tf / doc_len[doc_id] * w

    results = []
    for doc_id, score in scores.most_common():
        doc = docs[doc_id]
        if max_time is not None and (doc["total_time"] is None or doc["total_time"] > max_time):
            continue
        if serves is not None and doc["servings"] != serves:
            continue
        results.append((score, doc_id))
        if len(results) == top:
            break
    return results


def print_results(data, results):
    for rank, (score, doc_id) in enumerate(results, 1):
        doc = data["docs"][doc_id]
        print(f"{rank:2}. {score:.4f}  {doc['name']}  {doc['url']}")


COMPARE_QUERIES = [
    "chicken curry",
    "chocolate cake without eggs",
    "vegan pasta",
    "mary berry scones",
    "garlic butter prawns",
    "salt and pepper chicken wings",
]


def compare(data, queries=COMPARE_QUERIES, top=10, methods=("classic", "smooth")):
    """Print idf of every query term and the top results of two idf methods side by side."""
    N, index = data["N"], data["index"]
    a_name, b_name = methods
    a_idf, b_idf = IDF[a_name], IDF[b_name]
    for query in queries:
        print("=" * 100)
        print(f"QUERY: {query}")
        print(f"{'term':<15}{'df':>7}{a_name:>10}{b_name:>10}")
        for term in dict.fromkeys(tokenize(query)):
            df = len(index.get(term, []))
            if df:
                print(f"{term:<15}{df:>7}{a_idf(N, df):>10.3f}{b_idf(N, df):>10.3f}")
            else:
                print(f"{term:<15}{0:>7}{'-':>10}{'-':>10}")

        a = search(data, query, a_name, top)
        b = search(data, query, b_name, top)
        print(f"\n{'#':<3}{a_name:<48}{b_name:<48}")
        for rank in range(max(len(a), len(b))):
            left = data["docs"][a[rank][1]]["name"][:45] if rank < len(a) else ""
            right = data["docs"][b[rank][1]]["name"][:45] if rank < len(b) else ""
            print(f"{rank + 1:<3}{left:<48}{right:<48}")
        overlap = len({d for _, d in a} & {d for _, d in b})
        print(f"\ncommon results in top {top}: {overlap}")


if __name__ == "__main__":
    build_index()
