# Application image: PyLucene 10 (Lucene 10.0.0, Python 3.15) + libraries used by the project.
#   docker compose run --rm app python main.py lsearch "chicken curry"
FROM coady/pylucene:10

RUN pip install --no-cache-dir pyarrow==26.0.1 requests==2.34.2

WORKDIR /app
