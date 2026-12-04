# Imagen de la API (FastAPI + psycopg 3). Contexto de construcción: app/
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencias primero para aprovechar la caché de capas.
COPY requirements.txt .
RUN pip install --root-user-action=ignore -r requirements.txt

COPY . .

# Sin privilegios de root en ejecución.
RUN useradd --create-home --uid 10001 api
USER api

EXPOSE 8000
CMD ["uvicorn", "gym_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
