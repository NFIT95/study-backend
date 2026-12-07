FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    POETRY_VERSION=2.5.2 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_VIRTUALENVS_CREATE=true \
    PATH="/app/.venv/bin:$PATH"

RUN pip install --no-cache-dir "poetry==$POETRY_VERSION"

COPY pyproject.toml poetry.lock README.md ./

RUN poetry check && \
    poetry install \
    --no-interaction \
    --no-ansi \
    --no-root

COPY data ./data
COPY alembic ./alembic
COPY src/ ./src/

EXPOSE 8000

CMD ["sh", "-c", "python -m study_backend.database.seeder && exec uvicorn study_backend.main:app --host 0.0.0.0 --port 8000"]