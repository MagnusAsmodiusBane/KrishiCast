# The KrishiCast API: a small read-only service over the published forecasts.
# It never loads the model or weather: about 80 MB of memory when serving.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY config ./config
COPY alembic ./alembic
COPY alembic.ini ./
# Editable install keeps config/ next to the code, where the package looks for it.
RUN pip install -e ".[api]" \
    && useradd --create-home app
USER app

EXPOSE 8000
# Apply migrations, then serve. PORT is set by most cloud hosts; 8000 locally.
CMD ["sh", "-c", "alembic upgrade head && uvicorn krishicast.api.app:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
