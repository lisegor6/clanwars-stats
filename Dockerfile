FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
COPY pyproject.toml build-tools.lock requirements.lock alembic.ini ./
RUN pip install --no-cache-dir --require-hashes -r build-tools.lock
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY app ./app
COPY migrations ./migrations
RUN useradd --create-home appuser && mkdir -p /data/reports && chown -R appuser:appuser /app /data
USER appuser
CMD ["python", "-m", "app.main"]
