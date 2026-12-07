import os
import sys
import time
import json

from pyspark.sql import SparkSession, Row
from pyspark.sql import functions as F

from extractor import extract, fix_encoding, FIELDS

LIST_FIELDS = {"diets", "ingredients", "ingredient_ids", "instructions", "related_recipes"}


def to_row(path):
    name = os.path.basename(path)
    with open(path, "rb") as f:
        content = f.read()
    page_html = fix_encoding(content.decode("utf-8"))
    data = extract(page_html)
    if not data["url"]:
        data["url"] = "https://www.bbc.co.uk/food/recipes/" + name[:-5]
    rec = {f: (data[f] if f in LIST_FIELDS else (data[f] or None)) for f in FIELDS}
    rec["recipe_id"] = name[:-5]
    rec["file"] = name
    rec["size_bytes"] = len(content)
    return Row(**rec)


def main(recipes_dir, out_dir):
    t0 = time.time()
    spark = SparkSession.builder.appName("recipes_extract").getOrCreate()

    paths = sorted(
        os.path.join(recipes_dir, f) for f in os.listdir(recipes_dir) if f.endswith(".html")
    )
    recipes = spark.createDataFrame(spark.sparkContext.parallelize(paths, 64).map(to_row))
    recipes = (
        recipes
        .withColumn("rating_value", F.col("rating_value").cast("double"))
        .withColumn("rating_count", F.col("rating_count").cast("int"))
        .cache()
    )
    recipes.write.mode("overwrite").parquet(out_dir)

    stats = {
        "recipes": recipes.count(),
        "html_bytes": recipes.agg(F.sum("size_bytes")).first()[0],
        "with_cuisine": recipes.filter(F.col("cuisine").isNotNull()).count(),
        "with_author": recipes.filter(F.col("author").isNotNull()).count(),
        "with_rating": recipes.filter(F.col("rating_value").isNotNull()).count(),
        "seconds": round(time.time() - t0, 1),
    }
    with open(f"{out_dir}_stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2))
    spark.stop()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
