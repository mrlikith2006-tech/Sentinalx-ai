FROM python:3.12-slim
WORKDIR /srv
COPY backend/requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY backend /srv/backend
USER 65534:65534
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=4).close()"
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--no-access-log", "--timeout-graceful-shutdown", "10"]
