# NeuraHack 2026 - Water Loss & Leak Prioritization Command Platform (CPU only)
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Runtime dependencies first (cached layer): read from pyproject.toml, pinned by the dev lock file.
COPY requirements.lock pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/runtime-requirements.txt \
 && pip install -c requirements.lock -r /tmp/runtime-requirements.txt

# Application code (changes often; no dependency resolution needed).
COPY backend ./backend
RUN pip install --no-deps .

# Official Data_Pack copy only (no processed outputs, no local DB). Read-only at runtime.
COPY data/Data_Pack ./data/Data_Pack

RUN useradd --system --uid 10001 --home-dir /app neurahack \
 && mkdir -p /var/lib/neurahack /var/log/neurahack \
 && chown neurahack /var/lib/neurahack /var/log/neurahack

ENV NEURAHACK_DATA_DIR=/app/data/Data_Pack \
    NEURAHACK_DB_PATH=/var/lib/neurahack/cases.sqlite3 \
    NEURAHACK_OUTPUT_DIR=/var/lib/neurahack/processed \
    LOG_FILE=/var/log/neurahack/service.jsonl \
    LOG_LEVEL=INFO

USER neurahack
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=2).status == 200 else 1)"

# Single worker by design: scenario replay state is held in memory (see DECISIONS_AND_ASSUMPTIONS.md).
CMD ["uvicorn", "neurahack.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
