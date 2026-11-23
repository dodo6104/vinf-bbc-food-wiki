"""Spark job: JOIN of crawled BBC Food recipes with Wikipedia food articles.

    spark/run.sh join_wiki.py /app/data/spark/recipes /app/data/wiki/full /app/data/spark/joined

Three joins, all are equi-joins on a normalized name (lowercase, no accents,
no punctuation, singular), so Spark can do them as ordinary DataFrame joins:

  1. dish        recipe name n-grams      = wiki alias (title, alternate_name, redirect)
                 "Slow cooker chicken chasseur" -> n-gram "chicken chasseur" -> Chicken chasseur
                 the longest matching n-gram wins
  2. cuisine     BBC cuisine + " cuisine" = wiki alias
                 "French" -> French cuisine
  3. ingredient  BBC ingredient id        = wiki alias
                 "double_cream" -> Cream (via redirect "Double cream")

Output (Parquet):
  links/              recipe_id, link_type, page_id, title, matched, alias_source, ...
  recipes_enriched/   every recipe + attributes of its dish / cuisine / ingredients from Wikipedia
  stats.json, samples.json
"""
import sys
import json
import time

from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

from join_keys import normalize, ngrams, cuisine_keys

FOOD_QUALIFIER = (
    r"(?i)\([^)]*\b(food|dish|dishes|cuisine|cake|bread|sauce|soup|pastry|dessert|drink|"
    r"beverage|cheese|sausage|condiment|spice|herb|plant|fruit|vegetable|ingredient|pasta|"
    r"noodles?|salad|sandwich|snack|biscuit|cookie|pudding|pie|stew|curry|meat|fish|pepper)\b[^)]*\)"
)


normalize_udf = F.udf(normalize, T.StringType())
ngrams_udf = F.udf(ngrams, T.ArrayType(T.StructType([
    T.StructField("key", T.StringType()), T.StructField("n", T.IntegerType()),
    T.StructField("ends_at_head", T.BooleanType())])))
cuisine_udf = F.udf(cuisine_keys, T.ArrayType(T.StringType()))

def main(recipes_path, wiki_dir, out_dir):
    t0 = time.time()
    spark = SparkSession.builder.appName("join_wiki").getOrCreate()

    # prefer an exact article title over an alternate name over a redirect
    SOURCE_RANK = (
        F.when(F.col("alias_source") == "title", 0)
        .when(F.col("alias_source") == "alternate_name", 1)
        .otherwise(2)
    )

    recipes = spark.read.parquet(recipes_path).cache()
    pages = spark.read.parquet(f"{wiki_dir}/food_pages").cache()
    # one-word alternate names are mostly fragments of a list or ingredients
    # ("Butter" for Pe htaw bhut htamin, "Egg" for Bacon and egg pie), so they are dropped.
    # normalize() removes "(...)", so an alias with a qualifier is kept only if the
    # qualifier is about food: "Toast (food)" yes, "Orange (character)" / "Mint (candy)" no.
    aliases = (
        spark.read.parquet(f"{wiki_dir}/food_aliases")
        .withColumn("key", normalize_udf("alias"))
        .filter(F.length("key") > 2)
        .filter((F.col("source") != "alternate_name") | F.col("key").contains(" "))
        .filter(~F.col("alias").contains("(") | F.col("alias").rlike(FOOD_QUALIFIER))
        .select("page_id", "key", F.col("source").alias("alias_source"))
        .dropDuplicates(["page_id", "key"])
    )
    # the same rule for article titles: "Mint (candy)" must not be the herb mint
    page_info = pages.filter(
        ~F.col("title").contains("(") | F.col("title").rlike(FOOD_QUALIFIER)
    ).select(
        "page_id", "title", "has_infobox",
        F.lower("title").endswith("cuisine").alias("is_cuisine"),
    )
    aliases = aliases.join(page_info, "page_id").cache()

    # --- 1. dish: recipe name n-grams = alias ------------------------------------
    name_grams = recipes.select(
        "recipe_id", "name", F.explode(ngrams_udf("name")).alias("g")
    ).select("recipe_id", "name", F.col("g.key").alias("key"), F.col("g.n").alias("n"),
             F.col("g.ends_at_head").alias("ends_at_head"))

    dish_candidates = name_grams.join(aliases.filter(~F.col("is_cuisine")), "key")
    # best candidate: ends at the head word, then the longest, then infobox / title first
    best = Window.partitionBy("recipe_id").orderBy(
        F.desc("ends_at_head"), F.desc("n"), F.desc("has_infobox"), SOURCE_RANK, "page_id"
    )
    dish = (
        dish_candidates
        .withColumn("rank", F.row_number().over(best))
        .filter("rank = 1")
        .select(
            "recipe_id", F.lit("dish").alias("link_type"), "page_id", "title",
            F.col("key").alias("matched"), "alias_source", F.col("n").alias("n_tokens"),
            "ends_at_head",
        )
    )

    # --- 2. cuisine: "<BBC cuisine> cuisine" = alias -------------------------------
    cuisine_candidates = (
        recipes.filter(F.col("cuisine").isNotNull())
        .select("recipe_id", F.explode(cuisine_udf("cuisine")).alias("key"))
        .join(aliases.filter("is_cuisine"), "key")
    )
    cuisine = (
        cuisine_candidates
        .withColumn("rank", F.row_number().over(
            Window.partitionBy("recipe_id", "page_id").orderBy(SOURCE_RANK)))
        .filter("rank = 1")
        .select(
            "recipe_id", F.lit("cuisine").alias("link_type"), "page_id", "title",
            F.col("key").alias("matched"), "alias_source", F.lit(None).cast("int").alias("n_tokens"),
        )
    )

    # --- 3. ingredient: BBC ingredient id = alias ------------------------------------
    # only article titles and redirects: alternate names belong to dishes, not ingredients
    ingredient_candidates = (
        recipes.select("recipe_id", F.explode("ingredient_ids").alias("ingredient_id"))
        .withColumn("key", normalize_udf(F.regexp_replace("ingredient_id", "_", " ")))
        .join(aliases.filter(~F.col("is_cuisine") & (F.col("alias_source") != "alternate_name")), "key")
    )
    ingredient = (
        ingredient_candidates
        .withColumn("rank", F.row_number().over(
            Window.partitionBy("recipe_id", "ingredient_id").orderBy(F.desc("has_infobox"), SOURCE_RANK, "page_id")))
        .filter("rank = 1")
        .select(
            "recipe_id", F.lit("ingredient").alias("link_type"), "page_id", "title",
            F.col("key").alias("matched"), "alias_source", F.lit(None).cast("int").alias("n_tokens"),
        )
    )

    links = (
        dish.unionByName(cuisine, allowMissingColumns=True)
        .unionByName(ingredient, allowMissingColumns=True)
        .cache()
    )
    links.write.mode("overwrite").parquet(f"{out_dir}/links")

    # --- enriched recipes: recipe + Wikipedia attributes ----------------------------
    dish_aliases = aliases.groupBy("page_id").agg(F.collect_set("key").alias("dish_aliases"))
    dish_attrs = (
        dish.join(pages, ["page_id", "title"])
        .join(dish_aliases, "page_id", "left")
        .select(
            "recipe_id",
            F.col("page_id").alias("dish_page_id"),
            F.col("title").alias("dish_title"),
            F.col("url").alias("dish_url"),
            F.col("matched").alias("dish_matched"),
            F.col("country").alias("dish_country"),
            F.col("region").alias("dish_region"),
            F.col("main_ingredient").alias("dish_main_ingredient"),
            F.col("alternate_name").alias("dish_alternate_name"),
            "dish_aliases",
            F.col("course").alias("dish_course"),
            F.col("food_categories").alias("dish_categories"),
            F.col("abstract").alias("dish_abstract"),
        )
    )
    cuisine_attrs = (
        cuisine.join(pages.select("page_id", "url", "abstract"), "page_id")
        .groupBy("recipe_id")
        .agg(
            F.collect_list("title").alias("cuisine_titles"),
            F.collect_list("url").alias("cuisine_urls"),
            F.first("abstract").alias("cuisine_abstract"),
        )
    )
    ingredient_attrs = (
        ingredient.groupBy("recipe_id")
        .agg(F.collect_set("title").alias("ingredient_wiki_titles"))
    )
    enriched = (
        recipes
        .join(dish_attrs, "recipe_id", "left")
        .join(cuisine_attrs, "recipe_id", "left")
        .join(ingredient_attrs, "recipe_id", "left")
        .cache()
    )
    enriched.write.mode("overwrite").parquet(f"{out_dir}/recipes_enriched")

    # --- statistics -------------------------------------------------------------------
    n_recipes = recipes.count()

    def per_type(link_type):
        sub = links.filter(F.col("link_type") == link_type)
        return {
            "links": sub.count(),
            "recipes_with_link": sub.select("recipe_id").distinct().count(),
            "unique_wiki_pages": sub.select("page_id").distinct().count(),
        }

    stats = {
        "recipes": n_recipes,
        "wiki_food_pages": pages.count(),
        "wiki_aliases": aliases.count(),
        "dish": per_type("dish"),
        "cuisine": per_type("cuisine"),
        "ingredient": per_type("ingredient"),
        "recipes_with_any_link": links.select("recipe_id").distinct().count(),
        "unique_wiki_pages_total": links.select("page_id").distinct().count(),
        "dish_matched_by_n_tokens": {
            str(r["n_tokens"]): r["count"]
            for r in dish.groupBy("n_tokens").count().orderBy("n_tokens").collect()
        },
        "dish_ends_at_head": dish.filter("ends_at_head").count(),
        # 1 token = generic dish type ("Salad", "Tart"), 2+ tokens = specific dish ("Chicken chasseur")
        "dish_specific": {
            "links": dish.filter("n_tokens >= 2").count(),
            "unique_wiki_pages": dish.filter("n_tokens >= 2").select("page_id").distinct().count(),
        },
        "dish_matched_by_alias_source": {
            r["alias_source"]: r["count"] for r in dish.groupBy("alias_source").count().collect()
        },
        "top_dishes": [
            (r["title"], r["count"])
            for r in dish.groupBy("title").count().orderBy(F.desc("count")).limit(20).collect()
        ],
        "top_ingredient_pages": [
            (r["title"], r["count"])
            for r in ingredient.groupBy("title").count().orderBy(F.desc("count")).limit(20).collect()
        ],
        "seconds": round(time.time() - t0, 1),
    }
    with open(f"{out_dir}/stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2, ensure_ascii=False)

    samples = [
        {k: v for k, v in r.asDict().items() if v not in (None, [])}
        for r in enriched.filter(F.col("dish_title").isNotNull())
        .select("name", "url", "cuisine", "dish_title", "dish_matched", "dish_country",
                "dish_main_ingredient", "dish_alternate_name", "cuisine_titles", "ingredient_wiki_titles")
        .orderBy(F.desc("rating_count")).limit(15).collect()
    ]
    with open(f"{out_dir}/samples.json", "w", encoding="utf-8") as f:
        json.dump(samples, f, indent=2, ensure_ascii=False)

    print(json.dumps(stats, indent=2, ensure_ascii=False))
    spark.stop()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
