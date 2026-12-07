#!/bin/bash
set -e
JOB="$1"; shift
MSYS_NO_PATHCONV=1 docker exec -e PYTHONPATH=/app:/app/spark spark-master /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 \
  --driver-memory 2g \
  --executor-memory 2g \
  --conf spark.sql.shuffle.partitions=48 \
  --conf spark.executorEnv.PYTHONPATH=/app:/app/spark \
  "/app/spark/$JOB" "$@"
