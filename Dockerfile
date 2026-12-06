FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    HUB_DB_PATH=/data/hub.db

WORKDIR /app

# Unprivileged user; /data holds the database.
RUN useradd --system --uid 10001 --no-create-home hub \
    && mkdir /data && chown hub /data

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app.py .
COPY snippethub ./snippethub

USER hub
VOLUME /data
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/_stcore/health', timeout=4)"

CMD ["streamlit", "run", "app.py", "--server.port=8080", "--server.address=0.0.0.0", "--server.headless=true"]
