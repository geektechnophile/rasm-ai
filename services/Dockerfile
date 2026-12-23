# One image for the five Python services. Setup builds it once, with internet. After that nothing is ever downloaded.
ARG BASE=python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254

FROM ${BASE} AS app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
# Each package must match its SHA-256. --no-deps, so that nothing outside the list can slip in.
RUN pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: -r requirements.txt
COPY . .
# The containers run without root and cannot write here, so prepare everything now. A secret in the code stops the build.
RUN chmod -R a+rX . && python -m compileall -q . && python -m common.secretscan /app
USER 1000:1000

# The same image plus pytest, used by scripts/test.sh.
FROM app AS test
USER 0
RUN pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: -r requirements-test.txt
USER 1000:1000
