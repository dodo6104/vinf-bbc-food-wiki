import os
import sys
import json
import random

import pyarrow.parquet as pq

from config import DATA_DIR

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "spark"))
from join_keys import normalize

JOINED = os.path.join(DATA_DIR, "spark", "joined")


def tokens(*texts):
    return set(" ".join(normalize(t) for t in texts if t).split())


def main():
    rows = pq.read_table(os.path.join(JOINED, "recipes_enriched")).to_pylist()
    recipes = [r for r in rows if r["doc_type"] == "recipe"]
    links = pq.read_table(os.path.join(JOINED, "links")).to_pylist()
    dish_tokens = {l["recipe_id"]: l["n_tokens"] for l in links if l["link_type"] == "dish"}
    n = len(recipes)

    def share(k):
        return f"{k} ({k / n:.1%})"

    rows = []

    def add(attribute, have, new=None, note=""):
        rows.append({"attribute": attribute, "recipes": have, "new": new, "note": note})

    with_dish = [r for r in recipes if r["dish_title"]]
    specific = [r for r in with_dish if dish_tokens.get(r["recipe_id"], 0) >= 2]
    add("dish (any)", len(with_dish), note="recipe linked to a Wikipedia dish article")
    add("dish (specific, 2+ words)", len(specific), note="e.g. Chicken chasseur, not just Salad")

    origin = [r for r in recipes if r["dish_country"] or r["dish_region"]]
    origin_new = [r for r in origin if not r["cuisine"]]
    add("origin (country/region)", len(origin), len(origin_new), "new = BBC has no cuisine for the recipe")

    alias_new, new_alias_examples = [], []
    for r in with_dish:
        bbc = tokens(r["name"], r["description"], r["keywords"])
        new = [a for a in r["dish_aliases"] or [] if not set(a.split()) <= bbc]
        if new:
            alias_new.append(r)
            if len(new_alias_examples) < 400:
                new_alias_examples.append((r["name"], r["dish_title"], new[:4]))
    add("alternative names (aliases)", sum(1 for r in with_dish if r["dish_aliases"]), len(alias_new),
        "new = alias contains a word missing in BBC name/description/keywords")

    main_ing = [r for r in recipes if r["dish_main_ingredient"]]
    add("main ingredients of the dish", len(main_ing), len(main_ing), "typical ingredients, BBC has only this recipe's list")

    course = [r for r in recipes if r["dish_course"]]
    course_new = [r for r in course if not r["category"]]
    add("course", len(course), len(course_new), "new = BBC has no category")

    cats = [r for r in recipes if r["dish_categories"]]
    add("wiki categories", len(cats), len(cats), "e.g. Vegan cuisine, Tomato dishes, Italian soups")

    abstract = [r for r in recipes if r["dish_abstract"]]
    add("abstract of the dish", len(abstract), len(abstract), "BBC description is about the recipe, not the dish")

    cuisine = [r for r in recipes if r["cuisine_titles"]]
    add("cuisine article", len(cuisine), len(cuisine), f"of {sum(1 for r in recipes if r['cuisine'])} recipes with BBC cuisine")

    ingred = [r for r in recipes if r["ingredient_wiki_titles"]]
    avg_ing = sum(len(r["ingredient_wiki_titles"]) for r in ingred) / max(1, len(ingred))
    add("ingredient articles", len(ingred), len(ingred), f"on average {avg_ing:.1f} linked ingredients per recipe")

    nothing = [r for r in recipes if not (r["dish_title"] or r["cuisine_titles"] or r["ingredient_wiki_titles"])]

    report = {
        "recipes": n,
        "coverage": rows,
        "recipes_without_any_wiki_data": len(nothing),
        "origin_countries_top": sorted(
            {c: sum(1 for r in recipes if c in (r["dish_country"] or [])) for r in origin for c in r["dish_country"] or []}.items(),
            key=lambda x: -x[1])[:15],
        "new_alias_examples": random.Random(3).sample(new_alias_examples, 15),
    }
    with open(os.path.join(DATA_DIR, "eval_wiki.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print(f"recipes: {n}")
    print(f"{'attribute':<32}{'recipes with it':>20}{'new information':>20}   note")
    for row in rows:
        new = share(row["new"]) if row["new"] is not None else "-"
        print(f"{row['attribute']:<32}{share(row['recipes']):>20}{new:>20}   {row['note']}")
    print(f"recipes without any Wikipedia data: {share(len(nothing))}")
    print("top origin countries:", report["origin_countries_top"])
    print("new alias examples:")
    for name, dish, aliases in report["new_alias_examples"]:
        print(f"   {name}  ->  {dish}: {aliases}")


if __name__ == "__main__":
    main()
