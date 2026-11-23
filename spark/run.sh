#!/bin/bash
# Run a Spark job on the cluster from docker-compose.yml.
#   spark/run.sh wiki_extract.py /data/wiki/enwiki-...-pages-articles1.xml-p1p41242.bz2 /app/data/wiki/dev
# (paths as seen from the containers: /app = project, /data = VINF_DATA)
# The project is mounted on every worker, so PYTHONPATH is enough
# (jobs also import the original part-1 code: extractor.py, indexer.py).
set -e
JOB="$1"; shift
MSYS_NO_PATHCONV=1 docker exec -e PYTHONPATH=/app:/app/spark spark-master /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 \
  --driver-memory 2g \
  --executor-memory 2g \
  --conf spark.sql.shuffle.partitions=48 \
  --conf spark.executorEnv.PYTHONPATH=/app:/app/spark \
  "/app/spark/$JOB" "$@"
