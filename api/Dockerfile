# Build from the repository root so the engine package is available:
#   docker build -f api/Dockerfile -t poker-api .
#   docker run --rm -p 8000:8000 -e ALLOWED_ORIGINS=https://your-app.vercel.app poker-api
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1

WORKDIR /srv
COPY engine/ /srv/engine/
COPY api/ /srv/api/
# Optional extras, e.g. --build-arg API_EXTRAS="[redis,graph]" (docker-compose.yml sets them).
# Empty by default, so hosts that build this file as it is get the same image as before.
ARG API_EXTRAS=""
# Editable engine install keeps package data (equity matrix) next to the source.
RUN pip install -e /srv/engine -e "/srv/api${API_EXTRAS}" \
    && rm -rf /srv/engine/.venv /srv/api/.venv \
    && useradd --create-home app
USER app

ENV PORT=8000
# Games go to a throwaway SQLite file unless the host sets DATABASE_URL (use Postgres to keep
# them). /tmp because the app user cannot write to /srv.
ENV DATABASE_URL=sqlite:////tmp/poker.db
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/health')"
# Shell form so $PORT (set by Render/Fly/Heroku-style hosts) is honoured.
CMD uvicorn pokerapi.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers
