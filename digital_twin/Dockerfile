# Digital twin service — Phase 5 owned.
# Multi-stage, non-root, minimal runtime, health check, graceful shutdown.

FROM python:3.12-slim AS builder
WORKDIR /build
COPY digital_twin/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim AS runtime
WORKDIR /srv
# minimal runtime: no build tools, no pip cache, restricted user
RUN groupadd -r twin && useradd -r -g twin -u 10001 twin \
    && mkdir -p /srv/digital_twin && chown -R twin:twin /srv
COPY --from=builder /install /usr/local
COPY digital_twin /srv/digital_twin
USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    TWIN_HOST=0.0.0.0 TWIN_PORT=8010
EXPOSE 8010
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/health', timeout=4).close()"
# graceful shutdown: uvicorn timeout-graceful-shutdown
CMD ["python", "-m", "uvicorn", "digital_twin.api.app:app", \
     "--host", "0.0.0.0", "--port", "8010", \
     "--no-access-log", "--timeout-graceful-shutdown", "10"]
