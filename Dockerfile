FROM coady/pylucene:10

RUN pip install --no-cache-dir pyarrow==26.0.1 requests==2.34.2

WORKDIR /app
