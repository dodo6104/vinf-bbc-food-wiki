"""BFS crawler of BBC Food recipes.

The frontier is kept on disk (links.txt + index.txt), so the crawl can be stopped and resumed.
Only recipe pages are saved; other pages (chefs, collections, A-Z lists) are used to find links.
"""
import os
import re
import json
import time
import random
import requests

from config import DATA_DIR, RECIPES_DIR, LINKS_FILE, INDEX_FILE, RECIPE_LINKS_FILE, METADATA_FILE

BASE = "https://www.bbc.co.uk"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (VI school project crawler; FIIT STU)",
    "Accept": "text/html",
    "Accept-Language": "en-GB,en;q=0.9",
}

RE_FOOD = re.compile(r'href="(?:https?://www\.bbc\.co\.uk)?(/food(?:/[a-z0-9_\-]+)*)/?(?:#[^"]*)?"')
RE_RECIPE = re.compile(r'^/food/recipes/[a-z0-9_\-]+_\d+$')
RE_DISALLOWED = re.compile(r'^/food/(favourites|(menus|recipes)/[^/]+/shopping-list)')

RETRY_STATUS = {429, 500, 502, 503, 504}  # only these are worth retrying
SLEEP = (0.5, 1.0)  # random pause between requests in seconds (~1-2 requests/s)

session = requests.Session()
session.headers.update(HEADERS)


def fetch(path, retries=3):
    """Download one page -> (html or None, request metadata)."""
    meta = {"url": BASE + path}
    for attempt in range(1, retries + 1):
        meta["attempts"] = attempt
        wait = 5 * attempt
        try:
            start = time.time()
            r = session.get(BASE + path, timeout=20)
            meta.update({
                "final_url": r.url,
                "status": r.status_code,
                "content_type": r.headers.get("Content-Type", ""),
                "size_bytes": len(r.content),
                "elapsed_ms": round((time.time() - start) * 1000),
                "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            })
            time.sleep(random.uniform(*SLEEP))
            if r.status_code == 200:
                if "charset" not in meta["content_type"].lower():
                    r.encoding = "utf-8"  # BBC sends no charset; without this "½" becomes "Â½"
                return r.text, meta
            if r.status_code not in RETRY_STATUS:
                return None, meta
            if r.headers.get("Retry-After", "").isdigit():
                wait = max(wait, int(r.headers["Retry-After"]))
            print(f"  error {r.status_code}, retrying in {wait}s")
        except requests.RequestException as e:
            meta["error"] = str(e)
            print(f"  error {e}, retrying in {wait}s")
        if attempt < retries:
            time.sleep(wait)
    return None, meta


def recipe_file(path):
    return os.path.join(RECIPES_DIR, path.rsplit("/", 1)[-1] + ".html")


def write_atomic(file, text):
    # write to .tmp first, so an interrupted crawl never leaves a half-written file
    with open(file + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(file + ".tmp", file)


def load_state():
    """Frontier from disk -> (links, index of the next link to process)."""
    if os.path.exists(LINKS_FILE):
        with open(LINKS_FILE, encoding="utf-8") as f:
            links = [line.strip() for line in f if line.strip()]
    else:
        links = ["/food"]
        with open(LINKS_FILE, "w", encoding="utf-8") as f:
            f.write("/food\n")

    i = 0
    if os.path.exists(INDEX_FILE):
        with open(INDEX_FILE) as f:
            i = int(f.read().strip() or 0)
    return links, i


def save_index(i):
    with open(INDEX_FILE, "w") as f:
        f.write(str(i))


def crawl(max_pages=None):
    os.makedirs(RECIPES_DIR, exist_ok=True)
    print("Data directory:", DATA_DIR)

    links, i = load_state()
    seen = set(links)

    if not os.path.exists(RECIPE_LINKS_FILE):
        with open(RECIPE_LINKS_FILE, "w", encoding="utf-8") as f:
            for link in links:
                if RE_RECIPE.match(link):
                    f.write(BASE + link + "\n")
    with open(RECIPE_LINKS_FILE, encoding="utf-8") as f:
        recipe_count = sum(1 for line in f if line.strip())
    start = i
    print(f"Links in the frontier: {len(links)}, processed: {i}")

    with open(LINKS_FILE, "a", encoding="utf-8") as links_out, \
         open(RECIPE_LINKS_FILE, "a", encoding="utf-8") as recipes_out, \
         open(METADATA_FILE, "a", encoding="utf-8") as meta_out:
        while i < len(links) and (max_pages is None or i - start < max_pages):
            path = links[i]
            i += 1
            print(f"[{i}/{len(links)}] recipes: {recipe_count} | {path}")

            if RE_DISALLOWED.match(path):
                save_index(i)
                continue

            is_recipe = RE_RECIPE.match(path)
            file = recipe_file(path)

            if is_recipe and os.path.exists(file):
                # already downloaded (resumed crawl): only extract links again
                with open(file, encoding="utf-8") as f:
                    html = f.read()
                meta = None
            else:
                html, meta = fetch(path)
                if html is not None:
                    # a recipe is saved under its URL after redirects -> no duplicates
                    final = meta["final_url"].replace(BASE, "", 1).split("#")[0].rstrip("/")
                    if final != path:
                        seen.add(final)
                        is_recipe = RE_RECIPE.match(final)
                        file = recipe_file(final)
                        if is_recipe and os.path.exists(file):
                            html = None
                    meta["is_recipe"] = bool(is_recipe)
                    if html is not None and is_recipe:
                        write_atomic(file, html)
                        meta["file"] = os.path.basename(file)
                        print("  recipe saved")
                if html is None:
                    meta_out.write(json.dumps(meta, ensure_ascii=False) + "\n")
                    meta_out.flush()
                    save_index(i)
                    continue

            found = RE_FOOD.findall(html)
            new = 0
            for link in found:
                if link not in seen and not RE_DISALLOWED.match(link):
                    seen.add(link)
                    links.append(link)
                    links_out.write(link + "\n")
                    new += 1
                    if RE_RECIPE.match(link):
                        recipes_out.write(BASE + link + "\n")
                        recipe_count += 1
            links_out.flush()
            recipes_out.flush()

            if meta is not None:
                meta["links_found"] = len(found)
                meta["links_new"] = new
                meta_out.write(json.dumps(meta, ensure_ascii=False) + "\n")
                meta_out.flush()

            save_index(i)

    print("processed links:", i)
    print("links in the frontier:", len(links))
    print("recipe links found:", recipe_count)
    print("recipes on disk:", sum(1 for f in os.listdir(RECIPES_DIR) if f.endswith(".html")))


if __name__ == "__main__":
    crawl()
