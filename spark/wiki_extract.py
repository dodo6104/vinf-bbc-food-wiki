"""Spark job: Wikipedia XML dump (.bz2) -> food articles + their alternative names.

    spark/run.sh wiki_extract.py <dump.xml.bz2> <output_dir> [split_mb]

Output (Parquet):
  food_pages/    dishes: infobox (country, region, main_ingredient, ...), categories, abstract
  food_aliases/  alias -> page_id  (article title, alternate_name from the infobox, redirects)
  stats.json     counts
"""
import sys
import json
import time

from pyspark import StorageLevel
from pyspark.sql import SparkSession, Row
from pyspark.sql import functions as F
from pyspark.sql import types as T

from wiki_regex import parse_page, food_record, INFOBOX_FIELDS, LIST_FIELDS

FOOD_SCHEMA = T.StructType(
    [
        T.StructField("page_id", T.LongType()),
        T.StructField("title", T.StringType()),
        T.StructField("url", T.StringType()),
        T.StructField("has_infobox", T.BooleanType()),
        T.StructField("categories", T.ArrayType(T.StringType())),
        T.StructField("food_categories", T.ArrayType(T.StringType())),
        T.StructField("abstract", T.StringType()),
    ]
    + [
        T.StructField(f, T.ArrayType(T.StringType()) if f in LIST_FIELDS else T.StringType())
        for f in INFOBOX_FIELDS
    ]
    + [T.StructField("main_ingredient_links", T.ArrayType(T.StringType()))]
)


def parse_partition(records):
    """Each record = text up to '</page>'. Yields ('article'|'redirect'|'food', pair, food_record)."""
    for raw in records:
        page = parse_page(raw)
        if page is None:
            continue
        if page["redirect"]:
            yield ("redirect", (page["title"], page["redirect"]), None)
            continue
        yield ("article", None, None)
        rec = food_record(page)
        if rec is not None:
            yield ("food", None, rec)


def main(dump_path, out_dir, split_mb=64):
    t0 = time.time()
    spark = SparkSession.builder.appName("wiki_extract").getOrCreate()
    sc = spark.sparkContext

    # Hadoop TextInputFormat with the '</page>' delimiter -> 1 record = 1 page.
    # bz2 is splittable, so the dump is read in parallel in parts (splits).
    raw = sc.newAPIHadoopFile(
        dump_path,
        "org.apache.hadoop.mapreduce.lib.input.TextInputFormat",
        "org.apache.hadoop.io.LongWritable",
        "org.apache.hadoop.io.Text",
        conf={
            "textinputformat.record.delimiter": "</page>",
            "mapreduce.input.fileinputformat.split.maxsize": str(split_mb * 1024 * 1024),
        },
    ).map(lambda kv: kv[1])

    # the dump is decompressed and parsed only once; what does not fit in RAM goes to disk
    parsed = raw.mapPartitions(parse_partition).persist(StorageLevel.MEMORY_AND_DISK)

    counts = dict(parsed.map(lambda x: (x[0], 1)).reduceByKey(lambda a, b: a + b).collect())

    foods = spark.createDataFrame(
        parsed.filter(lambda x: x[0] == "food").map(lambda x: Row(**x[2])), FOOD_SCHEMA
    ).cache()
    redirects = spark.createDataFrame(
        parsed.filter(lambda x: x[0] == "redirect").map(lambda x: x[1]), ["alias", "target"]
    )

    # --- aliases: title, alternate_name and redirects pointing to a dish (JOIN) ---
    titles = foods.select("page_id", F.col("title").alias("alias"), F.lit("title").alias("source"))
    alt = foods.select("page_id", F.explode("alternate_name").alias("alias"), F.lit("alternate_name").alias("source"))
    redir = (
        redirects.join(foods.select("page_id", F.col("title").alias("target")), "target")
        .select("page_id", "alias", F.lit("redirect").alias("source"))
    )
    aliases = (
        titles.unionByName(alt).unionByName(redir)
        .withColumn("alias_norm", F.lower(F.trim(F.regexp_replace("alias", r"\s*\([^)]*\)", ""))))
        .dropDuplicates(["page_id", "alias_norm"])
    )

    foods.write.mode("overwrite").parquet(f"{out_dir}/food_pages")
    aliases.write.mode("overwrite").parquet(f"{out_dir}/food_aliases")

    stats = {
        "dump": dump_path,
        "partitions": raw.getNumPartitions(),
        "articles": counts.get("article", 0),
        "redirects": counts.get("redirect", 0),
        "food_pages": foods.count(),
        "food_pages_with_infobox": foods.filter("has_infobox").count(),
        "aliases": aliases.count(),
        "aliases_by_source": {r["source"]: r["count"] for r in aliases.groupBy("source").count().collect()},
        "seconds": round(time.time() - t0, 1),
    }
    with open(f"{out_dir}/stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2, ensure_ascii=False)
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    spark.stop()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], *(int(a) for a in sys.argv[3:]))
