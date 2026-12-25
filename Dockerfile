# ---- Stage 1: compile the C++ engines ----------------------------------------
FROM python:3.10-slim AS engines

RUN apt-get update \
    && apt-get install -y --no-install-recommends g++ make libglpk-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY Makefile ./
COPY engine ./engine
RUN make web-real uh-random

# ---- Stage 2: the web app, without the toolchain -----------------------------
FROM python:3.10-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends libglpk40 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY start.py ./
COPY app ./app
COPY data ./data
COPY --from=engines /src/bin ./bin

# output/ is only needed to run an engine by hand. /data is where the volume with
# study results is mounted.
# The link keeps start commands that still say "python web_app_simple.py" working.
RUN mkdir -p output /data && ln -s start.py web_app_simple.py

# Run both engines once, so a broken image fails to build instead of going live.
RUN export DATA_DIR=/tmp \
    && echo -99 | bin/run_web data/car.txt | grep -q "FINAL RECOMMENDATION" \
    && printf '2\n4\n13\n-99\n' | bin/main_uh_random data/car.txt | grep -q "FINAL RECOMMENDATION" \
    && python -c "import app.server" \
    && rm -rf /tmp/sessions output/*

ENV PYTHONUNBUFFERED=1 SKIP_BUILD=1

# One process on purpose: running engines are tracked in memory, so a second worker
# would not find them. If you put gunicorn in front, keep a single worker:
#   gunicorn --workers 1 --threads 8 "app.server:create_app()"
CMD ["python", "start.py"]
