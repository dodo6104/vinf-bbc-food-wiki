"""REGEX extraction of recipes from the downloaded BBC Food HTML -> data/recipes.tsv.

Visible HTML is used for what is shown on the page (name, author, ingredients, method, ...),
the schema.org JSON-LD block only for fields that are not shown (category, cuisine, keywords,
dates, ISO durations like PT30M).
"""
import os
import re
import csv
import json
import time
import html as htmlmod

from config import RECIPES_DIR, RECIPES_TSV

JS = r'"((?:[^"\\]|\\.)*)"'  # a JSON string value (with escaped quotes)

RE_LD = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S)

RE_PUBLISHED = re.compile(r'"datePublished":' + JS)
RE_MODIFIED = re.compile(r'"dateModified":' + JS)
RE_PREP = re.compile(r'"prepTime":' + JS)
RE_COOK = re.compile(r'"cookTime":' + JS)
RE_CATEGORY = re.compile(r'"recipeCategory":' + JS)
RE_CUISINE = re.compile(r'"recipeCuisine":' + JS)
RE_KEYWORDS = re.compile(r'"keywords":' + JS)

RE_CANONICAL = re.compile(r'<link[^>]*rel="canonical"[^>]*href="([^"]+)"')
RE_NAME = re.compile(r'<h1[^>]*id="main-heading"[^>]*>(.*?)</h1>', re.S)
RE_DESC = re.compile(r'<p[^>]*data-testid="recipe-description"[^>]*>(.*?)</p>', re.S)
RE_AUTHOR = re.compile(r'<p>By <a href="/food/chefs/[a-z0-9_\-]+"[^>]*>(.*?)</a>')
RE_CHEF = re.compile(r'href="/food/chefs/([a-z0-9_\-]+)"')
RE_YIELD = re.compile(r'<dt>Serve</dt><dd>(.*?)</dd>')
RE_RATING = re.compile(r'An average of (?:<!-- -->)?([\d.]+)(?:<!-- -->)? out of 5 stars from (?:<!-- -->)?([1-9]\d*)')
RE_INGREDIENTS_BLOCK = re.compile(r'data-testid="recipe-ingredients"(.*?)data-testid="recipe-method"', re.S)
RE_METHOD_BLOCK = re.compile(r'data-testid="recipe-method".*?<ol[^>]*>(.*?)</ol>', re.S)
RE_LI = re.compile(r'<li[^>]*>(.*?)</li>', re.S)
RE_DIET = re.compile(r'href="/food/diets/([a-z0-9_\-]+)"')
RE_INGREDIENT_ID = re.compile(r'href="/food/([a-z0-9_\-]+)" data-testid="ingredient-derived-link"')
RE_PREP_TEXT = re.compile(r'<dt>Prepare</dt><dd>(.*?)</dd>')
RE_COOK_TEXT = re.compile(r'<dt>Cook</dt><dd>(.*?)</dd>')
RE_TIPS = re.compile(r'data-testid="recipe-tips".*?<p>(.*?)</p>', re.S)
RE_RELATED_BLOCK = re.compile(r'id="related-recipes"(.*?)</main>', re.S)
RE_RECIPE_LINK = re.compile(r'href="/food/recipes/([a-z0-9_\-]+_\d+)"')
RE_TAG = re.compile(r'<[^>]+>')
RE_INLINE_TAG = re.compile(r'</?(?:a|span|strong|em|b|i)\b[^>]*>')
RE_SPACES = re.compile(r'\s+')
RE_SPACE_PUNCT = re.compile(r'\s+([,.;:!?)])|(\()\s+')


def fix_encoding(text):
    """Fix HTML downloaded with a wrong encoding (Â½ -> ½, â€“ -> –).
    If the text is already correct, encode('latin-1') fails and the original is returned."""
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def unjson(s):
    try:
        return json.loads('"' + s + '"')
    except ValueError:
        return s


def clean(text):
    """HTML fragment -> plain text (tags removed, entities decoded, spaces normalized)."""
    text = RE_INLINE_TAG.sub("", text)
    text = RE_TAG.sub(" ", text)
    text = htmlmod.unescape(text)
    return RE_SPACE_PUNCT.sub(lambda m: m.group(1) or m.group(2), RE_SPACES.sub(" ", text)).strip()


def first(regex, text, group=1):
    m = regex.search(text)
    return m.group(group) if m else ""


def html_list(regex, text):
    """Find a block with `regex`, then return the cleaned text of every <li> in it."""
    m = regex.search(text)
    if not m:
        return []
    return [item for item in (clean(li) for li in RE_LI.findall(m.group(1))) if item]


def uniq(items):
    return list(dict.fromkeys(items))


def extract(page_html):
    """One recipe page -> dict with all extracted fields."""
    ld = " ".join(RE_LD.findall(page_html))

    rating = RE_RATING.search(page_html)
    related = RE_RELATED_BLOCK.search(page_html)

    return {
        "url": first(RE_CANONICAL, page_html),
        "name": clean(first(RE_NAME, page_html)),
        "description": clean(first(RE_DESC, page_html)),
        "author": clean(first(RE_AUTHOR, page_html)),
        "chef_id": first(RE_CHEF, page_html),
        "date_published": first(RE_PUBLISHED, ld),
        "date_modified": first(RE_MODIFIED, ld),
        "prep_time": first(RE_PREP, ld),
        "cook_time": first(RE_COOK, ld),
        "prep_time_text": clean(first(RE_PREP_TEXT, page_html)),
        "cook_time_text": clean(first(RE_COOK_TEXT, page_html)),
        "servings": clean(first(RE_YIELD, page_html)),
        "category": clean(unjson(first(RE_CATEGORY, ld))),
        "cuisine": clean(unjson(first(RE_CUISINE, ld))),
        "keywords": clean(unjson(first(RE_KEYWORDS, ld))),
        "rating_count": rating.group(2) if rating else "",
        "rating_value": rating.group(1) if rating else "",
        "diets": uniq(RE_DIET.findall(page_html)),
        "ingredients": html_list(RE_INGREDIENTS_BLOCK, page_html),
        "ingredient_ids": uniq(RE_INGREDIENT_ID.findall(page_html)),
        "instructions": html_list(RE_METHOD_BLOCK, page_html),
        "tips": clean(first(RE_TIPS, page_html)),
        "related_recipes": uniq(RE_RECIPE_LINK.findall(related.group(1))) if related else [],
    }


FIELDS = [
    "url", "name", "description", "author", "chef_id",
    "date_published", "date_modified",
    "prep_time", "cook_time", "prep_time_text", "cook_time_text", "servings",
    "category", "cuisine", "keywords", "rating_count", "rating_value",
    "diets", "ingredients", "ingredient_ids", "instructions", "tips",
    "related_recipes",
]


def to_row(data):
    # lists are joined with " | " into one TSV cell
    return [" | ".join(data[f]) if isinstance(data[f], list) else data[f] for f in FIELDS]


def build_tsv(recipes_dir=RECIPES_DIR, tsv_path=RECIPES_TSV):
    files = sorted(f for f in os.listdir(recipes_dir) if f.endswith(".html"))
    print(f"Processing {len(files)} recipes from {recipes_dir}")

    with open(tsv_path, "w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, delimiter="\t")
        writer.writerow(FIELDS + ["file", "size_bytes", "downloaded_at"])

        for n, name in enumerate(files, 1):
            path = os.path.join(recipes_dir, name)
            with open(path, encoding="utf-8") as f:
                page_html = fix_encoding(f.read())

            data = extract(page_html)
            if not data["url"]:
                data["url"] = "https://www.bbc.co.uk/food/recipes/" + name[:-5]

            writer.writerow(to_row(data) + [
                name,
                os.path.getsize(path),
                time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path))),
            ])
            if n % 500 == 0:
                print(f"  {n}/{len(files)}")

    print("TSV saved:", tsv_path)


if __name__ == "__main__":
    build_tsv()