FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN addgroup --system --gid 10001 opspilot \
    && adduser --system --uid 10001 --ingroup opspilot --home /nonexistent opspilot

COPY pyproject.toml README.md LICENSE ./
COPY backend ./backend
COPY simulator ./simulator
COPY alembic.ini ./
COPY migrations ./migrations

RUN python -m pip install --no-cache-dir .

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; response = urlopen('http://127.0.0.1:8000/health/live', timeout=3); raise SystemExit(0 if response.status == 200 else 1)"]

CMD ["uvicorn", "backend.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
