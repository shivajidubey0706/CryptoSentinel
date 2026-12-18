# CryptoSentinel API. Build from the backend/ folder:
#   docker build -t cryptosentinel-api .
#   docker run -p 8000:8000 -v cs-data:/app/data --env-file .env cryptosentinel-api
# /app/data must be a persistent volume (SQLite database + model artefacts).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

# Hosts such as Render set PORT; 8000 is the fallback.
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/health')"
# One worker: SQLite and the in-process scheduler lease are designed for a single writer process.
# The shell only fills in PORT; exec makes Uvicorn the main foreground process, so it receives stop signals.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
