import sys
import json
import time

from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

from join_keys import normalize, ngrams, cuisine_keys, ingredient_key

FOOD_QUALIFIER = (
    r"(?i)\([^)]*\b(food|dish|dishes|cuisine|cake|bread|sauce|soup|pastry|dessert|drink|"
    r"beverage|cheese|sausage|condiment|spice|herb|plant|fruit|vegetable|ingredient|pasta|"
    r"noodles?|salad|sandwich|snack|biscuit|cookie|pudding|pie|stew|curry|meat|fish|pepper)\b[^)]*\)"
)
DISH_CATEGORY = (
    r"(?i)\b(dishes|cuisine|foods|desserts|cakes|breads|pastries|soups|stews|sauces|condiments|salads|"
    r"sandwiches|cheeses|sausages|confectionery|snack foods|dumplings|noodles|pasta|curries|cookies|pies|"
    r"puddings|drinks|beverages|cocktails|liqueurs|teas)\b"
)
DISH_HEAD = (
    r"\b(salad|cake|pie|soup|stew|sauce|bread|tart|curry|pudding|sandwich|burger|pancake|biscuit|cookie|"
    r"dessert|latte|cocktail|dip|crumble|roll|toast|omelette|risotto|pasta|noodle)$"
)


normalize_udf = F.udf(normalize, T.StringType())
ngrams_udf = F.udf(ngrams, T.ArrayType(T.StructType([
    T.StructField("key", T.StringType()), T.StructField("n", T.IntegerType()),
    T.StructField("ends_at_head", T.BooleanType())])))
cuisine_udf = F.udf(cuisine_keys, T.ArrayType(T.StringType()))
ingredient_udf = F.udf(ingredient_key, T.StringType())

def main(recipes_path, wiki_dir, out_dir):
    t0 = time.time()
    spark = SparkSession.builder.appName("join_wiki").getOrCreate()

    SOURCE_RANK = (
        F.when(F.col("alias_source") == "title", 0)
        .when(F.col("alias_source") == "redirect", 1)
        .otherwise(2)
    )

    recipes = spark.read.parquet(recipes_path).cache()
    pages = spark.read.parquet(f"{wiki_dir}/food_pages").cache()
    aliases = (
        spark.read.parquet(f"{wiki_dir}/food_aliases")
        .withColumn("key", normalize_udf("alias"))
        .filter(F.length("key") > 2)
        .filter((F.col("source") != "alternate_name") | F.col("key").contains(" "))
        .filter(~F.col("alias").contains("(") | F.col("alias").rlike(FOOD_QUALIFIER))
        .select("page_id", "key", "alias", F.col("source").alias("alias_source"))
        .withColumn("rank", F.row_number().over(
            Window.partitionBy("page_id", "key").orderBy(SOURCE_RANK)))
        .filter("rank = 1")
        .drop("rank")
    )
    page_info = pages.filter(
        ~F.col("title").contains("(") | F.col("title").rlike(FOOD_QUALIFIER)
    ).select(
        "page_id", "title", "has_infobox",
        F.lower("title").endswith("cuisine").alias("is_cuisine"),
        (F.col("has_infobox") | (F.col("food_signal") == "definition")
         | F.exists("food_categories", lambda c: c.rlike(DISH_CATEGORY))).alias("is_dish_page"),
        F.col("title").contains("(").alias("disambiguated"),
    )
    aliases = aliases.join(page_info, "page_id").cache()

    name_grams = recipes.select(
        "recipe_id", "name", F.explode(ngrams_udf("name")).alias("g")
    ).select("recipe_id", "name", F.col("g.key").alias("key"), F.col("g.n").alias("n"),
             F.col("g.ends_at_head").alias("ends_at_head"))

    dish_candidates = (
        name_grams.filter("ends_at_head")
        .join(aliases.filter(~F.col("is_cuisine") & (F.col("alias_source") != "alternate_name")), "key")
        .filter(F.col("is_dish_page") | ~F.col("key").rlike(DISH_HEAD))
    )
    def words(col):
        return F.concat(F.lit(" "), F.trim(F.regexp_replace(F.lower(col), r"[^\p{L}\p{N}]+", " ")), F.lit(" "))
    verbatim = (F.col("alias_source") == "title") & words("name").contains(
        words(F.regexp_replace("alias", r"\s*\([^)]*\)", "")))
    best = Window.partitionBy("recipe_id").orderBy(
        F.desc("n"), F.desc("has_infobox"), "disambiguated", F.desc("verbatim"), SOURCE_RANK, "page_id"
    )
    dish = (
        dish_candidates
        .withColumn("verbatim", verbatim)
        .withColumn("rank", F.row_number().over(best))
        .filter("rank = 1")
        .select(
            "recipe_id", F.lit("dish").alias("link_type"), "page_id", "title",
            F.col("key").alias("matched"), "alias_source", F.col("n").alias("n_tokens"),
            "ends_at_head",
        )
    )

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

    ingredient_candidates = (
        recipes.select("recipe_id", F.explode("ingredient_ids").alias("ingredient_id"))
        .withColumn("key", ingredient_udf("ingredient_id"))
        .filter(F.col("key").isNotNull())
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

    dish_aliases = aliases.groupBy("page_id").agg(F.collect_set("key").alias("dish_aliases"))
    wiki_dishes = (
        pages.join(dish_aliases, "page_id", "left_outer")
        .select(
            F.col("page_id").alias("dish_page_id"),
            F.col("title").alias("dish_title"),
            F.col("url").alias("dish_url"),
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
    dish_links = dish.select(
        "recipe_id",
        F.col("page_id").alias("dish_page_id"),
        F.col("matched").alias("dish_matched"),
        F.col("n_tokens").alias("dish_n_tokens"),
    )
    dish_attrs = wiki_dishes.join(dish_links, "dish_page_id", "left_outer")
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
        .join(dish_attrs, "recipe_id", "full_outer")
        .join(cuisine_attrs, "recipe_id", "left_outer")
        .join(ingredient_attrs, "recipe_id", "left_outer")
        .withColumn("doc_type", F.when(F.col("file").isNotNull(), "recipe").otherwise("wiki"))
        .cache()
    )
    enriched.write.mode("overwrite").parquet(f"{out_dir}/recipes_enriched")

    n_recipes = recipes.count()
    by_type = {r["doc_type"]: r["count"] for r in enriched.groupBy("doc_type").count().collect()}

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
        "full_outer_join": {
            "rows": enriched.count(),
            "recipes": by_type.get("recipe", 0),
            "recipes_with_dish": enriched.filter((F.col("doc_type") == "recipe") & F.col("dish_title").isNotNull()).count(),
            "recipes_without_dish": enriched.filter((F.col("doc_type") == "recipe") & F.col("dish_title").isNull()).count(),
            "wiki_without_recipe": by_type.get("wiki", 0),
        },
        "dish_matched_by_n_tokens": {
            str(r["n_tokens"]): r["count"]
            for r in dish.groupBy("n_tokens").count().orderBy("n_tokens").collect()
        },
        "dish_ends_at_head": dish.filter("ends_at_head").count(),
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
        for r in enriched.filter((F.col("doc_type") == "recipe") & F.col("dish_title").isNotNull())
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
