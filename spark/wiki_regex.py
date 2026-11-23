"""REGEX parsing of a single <page> from the Wikipedia XML dump.

Plain Python without Spark: Spark calls it for every record (wiki_extract.py)
and it can also be tested on its own (test_wiki_regex.py).
"""
import re
import html

RE_TITLE = re.compile(r"<title>(.*?)</title>")
RE_NS = re.compile(r"<ns>(\d+)</ns>")
RE_ID = re.compile(r"<id>(\d+)</id>")  # first <id> in a page = page id (revision id comes later)
RE_REDIRECT = re.compile(r'<redirect title="([^"]*)"')
RE_TEXT = re.compile(r"<text\b[^>]*>(.*?)</text>", re.S)

# --- food articles ------------------------------------------------------------
RE_INFOBOX_FOOD = re.compile(r"\{\{\s*Infobox[ _](?:prepared[ _])?food\b", re.I)
RE_CATEGORY = re.compile(r"\[\[\s*Category\s*:\s*([^\]|]+?)\s*(?:\|[^\]]*)?\]\]", re.I)
RE_FOOD_CATEGORY = re.compile(
    r"\b(dishes|cuisine|foods|desserts|cakes|breads|pastries|soups|stews|sauces|"
    r"condiments|salads|sandwiches|cheeses|sausages|confectionery|snack foods|"
    r"dumplings|noodles|pasta|curries|cookies|pies|puddings)\b", re.I)

# --- infobox ------------------------------------------------------------------
RE_BRACES = re.compile(r"\{\{|\}\}")
RE_FIELD_TOKENS = re.compile(r"\{\{|\}\}|\[\[|\]\]|\|")
RE_KEY_VALUE = re.compile(r"^\s*([A-Za-z_ ]+?)\s*=(.*)$", re.S)
INFOBOX_FIELDS = [
    "name", "alternate_name", "country", "region", "national_cuisine", "creator",
    "year", "course", "type", "served", "main_ingredient", "minor_ingredient",
    "variations",
]
LIST_FIELDS = {"alternate_name", "country", "region", "national_cuisine", "course",
               "type", "main_ingredient", "minor_ingredient", "variations"}

# --- wikitext cleanup ---------------------------------------------------------
RE_COMMENT = re.compile(r"<!--.*?-->", re.S)
RE_REF = re.compile(r"<ref\b[^>/]*/>|<ref\b[^>]*>.*?</ref>", re.S | re.I)
RE_LIST_TEMPLATE = re.compile(r"\{\{\s*(?:hlist|flatlist|plainlist|ubl|unbulleted list|nowrap|lang\|[a-z-]+)\s*\|?", re.I)
RE_FILE_LINK = re.compile(r"\[\[(?:File|Image):[^\[\]]*(?:\[\[[^\]]*\]\][^\[\]]*)*\]\]", re.I)
RE_LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]|]*)\]\]")
RE_LINK_TARGET = re.compile(r"\[\[([^\]|#]+)")
RE_EXT_LINK = re.compile(r"\[https?://\S+\s*([^\]]*)\]")
RE_HTML_TAG = re.compile(r"<[^>]+>")
RE_BR = re.compile(r"<br\s*/?>", re.I)
RE_QUOTES = re.compile(r"'{2,}")
RE_LIST_SPLIT = re.compile(r"\s*(?:,|;|\n|\*|\band\b|\bor\b|\bas well as\b)\s*")
# names may contain "and" ("Bacon, lettuce and tomato", "Trinidad and Tobago",
# "Central and Eastern Europe"), so they are not split on it
RE_NAME_SPLIT = re.compile(r"\s*(?:,|;|\n|\*|\bor\b)\s*")
NAME_FIELDS = {"alternate_name", "variations", "country", "region", "national_cuisine"}
RE_PARENS = re.compile(r"\s*\([^)]*\)")
RE_SPACES = re.compile(r"[ \t]+")
RE_EMPTY_PARENS = re.compile(r"\s*\(\s*(?:[,;]\s*)*\)")
# templates whose text belongs to the sentence: {{nihongo|'''Sushi'''|寿司}} -> Sushi,
# {{lang|fr|poulet}} -> poulet
# Only the opening part is replaced ("{{nihongo|'''Sushi'''|" -> "'''Sushi'''{{"), so the
# rest of the template, even with nested templates, is removed later by strip_templates.
RE_NIHONGO = re.compile(r"\{\{\s*nihongo\s*\|([^|{}]*)(\||\}\})", re.I)
RE_LANG = re.compile(r"\{\{\s*(?:lang|transl)\s*\|[^|{}]*\|([^|{}]*)(\||\}\})", re.I)


def keep_first_arg(m):
    return m.group(1) + ("{{" if m.group(2) == "|" else "")


def parse_page(raw):
    """<page>...</page> -> dict, or None (only articles, ns=0)."""
    start = raw.find("<page>")
    if start == -1:
        return None
    raw = raw[start:]
    ns = RE_NS.search(raw)
    if not ns or ns.group(1) != "0":
        return None
    title = html.unescape(RE_TITLE.search(raw).group(1))
    redirect = RE_REDIRECT.search(raw)
    text = RE_TEXT.search(raw)
    return {
        "page_id": int(RE_ID.search(raw).group(1)),
        "title": title,
        "redirect": html.unescape(redirect.group(1)) if redirect else None,
        "text": html.unescape(text.group(1)) if text else "",
    }


def find_template(text, start_match):
    """Return the whole {{...}} from start_match to the matching }} (counts nested {{ }})."""
    depth = 0
    for m in RE_BRACES.finditer(text, start_match.start()):
        depth += 1 if m.group() == "{{" else -1
        if depth == 0:
            return text[start_match.start():m.end()]
    return text[start_match.start():]


def strip_templates(text):
    """Remove all {{...}} templates (including nested ones)."""
    out, depth, last = [], 0, 0
    for m in RE_BRACES.finditer(text):
        if m.group() == "{{":
            if depth == 0:
                out.append(text[last:m.start()])
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0:
                last = m.end()
    if depth == 0:
        out.append(text[last:])
    return "".join(out)


def clean_value(value):
    """Infobox value in wikitext -> plain text (links, templates, refs removed)."""
    value = RE_COMMENT.sub("", value)
    value = RE_REF.sub("", value)
    value = RE_BR.sub(", ", value)
    value = RE_LIST_TEMPLATE.sub("", value)
    value = strip_templates(value).replace("}}", "")
    value = RE_LINK.sub(r"\1", value)
    value = RE_EXT_LINK.sub(r"\1", value)
    value = RE_HTML_TAG.sub("", value)
    value = RE_QUOTES.sub("", value).replace("|", ", ")
    return RE_SPACES.sub(" ", value).strip(" ,;\n")


def split_fields(body):
    """Split the infobox body on '|' that are not inside nested [[...]] or {{...}}.

    Works for both layouts: one field per line and all fields on one line.
    """
    parts, templates, links, last = [], 0, 0, 0
    for m in RE_FIELD_TOKENS.finditer(body):
        token = m.group()
        if token == "{{":
            templates += 1
        elif token == "}}":
            templates = max(0, templates - 1)
        elif token == "[[":
            links += 1
        elif token == "]]":
            links = max(0, links - 1)
        elif templates == 0 and links == 0:
            parts.append(body[last:m.start()])
            last = m.end()
    parts.append(body[last:])
    return [m.groups() for m in map(RE_KEY_VALUE.match, parts) if m]


def split_list(value, splitter=RE_LIST_SPLIT):
    """'water, olive oil and garlic (raw)' -> ['water', 'olive oil', 'garlic']."""
    items = []
    for item in splitter.split(RE_PARENS.sub("", value)):
        item = item.strip(" .:-")
        if item and len(item) < 80 and item.lower() not in ("other", "others", "etc", "various", "variable"):
            items.append(item)
    return list(dict.fromkeys(items))


def parse_infobox(text):
    """Fields of {{Infobox food}} as a dict, or None if the article has no such infobox."""
    m = RE_INFOBOX_FOOD.search(text)
    if not m:
        return None
    body = find_template(text, m)[2:-2]
    fields = {}
    for key, value in split_fields(body):
        key = key.strip().lower().replace(" ", "_")
        if key not in INFOBOX_FIELDS:
            continue
        links = [link.strip() for link in RE_LINK_TARGET.findall(value)]
        cleaned = clean_value(value)
        if not cleaned:
            continue
        if key in LIST_FIELDS:
            fields[key] = split_list(cleaned, RE_NAME_SPLIT if key in NAME_FIELDS else RE_LIST_SPLIT)
        else:
            fields[key] = cleaned
        if key == "main_ingredient":
            fields["main_ingredient_links"] = list(dict.fromkeys(links))
    return fields


def abstract(text, max_len=600):
    """First paragraph of the article without templates, references and images."""
    text = RE_COMMENT.sub("", text)
    text = RE_REF.sub("", text)
    text = RE_NIHONGO.sub(keep_first_arg, text)
    text = RE_LANG.sub(keep_first_arg, text)
    text = strip_templates(text)
    text = RE_FILE_LINK.sub("", text)
    for para in text.split("\n"):
        para = para.strip()
        if not para or para[0] in "|{}[=*#:!<" and not para.startswith("[[") or para.startswith("[[Category"):
            continue
        para = RE_LINK.sub(r"\1", para)
        para = RE_EXT_LINK.sub(r"\1", para)
        para = RE_QUOTES.sub("", RE_HTML_TAG.sub("", para))
        para = RE_EMPTY_PARENS.sub("", para)
        para = RE_SPACES.sub(" ", para).strip()
        if len(para) > 40:
            return para[:max_len]
    return ""


def food_record(page):
    """Article -> food record, or None if the article is not about food."""
    text = page["text"]
    categories = list(dict.fromkeys(RE_CATEGORY.findall(text)))
    food_categories = [c for c in categories if RE_FOOD_CATEGORY.search(c)]
    infobox = parse_infobox(text)
    if infobox is None and not food_categories:
        return None
    infobox = infobox or {}
    rec = {
        "page_id": page["page_id"],
        "title": page["title"],
        "url": "https://en.wikipedia.org/wiki/" + page["title"].replace(" ", "_"),
        "has_infobox": bool(infobox) or RE_INFOBOX_FOOD.search(text) is not None,
        "categories": categories,
        "food_categories": food_categories,
        "abstract": abstract(text),
    }
    for field in INFOBOX_FIELDS + ["main_ingredient_links"]:
        value = infobox.get(field)
        if field in LIST_FIELDS or field == "main_ingredient_links":
            rec[field] = value if isinstance(value, list) else ([value] if value else [])
        else:
            rec[field] = value if isinstance(value, str) else (", ".join(value) if value else None)
    return rec
