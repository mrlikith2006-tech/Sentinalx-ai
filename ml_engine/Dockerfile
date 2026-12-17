# Training-only batch image for the deterministic preprocessing pipeline.
# Build context is this directory (ml_engine/):
#   docker build -t sentinelai-x-ml:dev ml_engine
# This image does not serve a production inference API and does not train or
# promote a model. It is a packaging aid for the Phase 3 pipeline and was not
# built in the current development environment.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv
COPY requirements.txt /srv/requirements.txt
RUN python -m pip install --no-cache-dir -r /srv/requirements.txt
COPY . /srv/ml_engine
RUN mkdir -p /srv/artifacts && chown 65534:65534 /srv/artifacts

USER 65534:65534
VOLUME ["/srv/artifacts"]
ENTRYPOINT ["python", "-m", "ml_engine.training.preprocessing"]
CMD ["--source", "synthetic", "--output", "/srv/artifacts/synthetic-v1", "--include-text"]
