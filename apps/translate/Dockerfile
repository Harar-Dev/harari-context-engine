# translate.harar.dev - Harari translation web app.
#
# Build context is the repository root, not this directory: the app imports
# harari_ctx and the engine resolves its lexicon/parallel/grammar artifacts
# relative to the package's parent (harari_ctx/translate.py: ROOT = parent.parent).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Requirements first so editing the app does not invalidate the pip layer.
COPY apps/translate/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Keep the repo layout the engine expects: /app/harari_ctx + /app/exports + /app/results.
COPY harari_ctx /app/harari_ctx
COPY apps/translate/__init__.py /app/apps/translate/__init__.py
COPY apps/translate/harar_web /app/apps/translate/harar_web
COPY exports/lexicon.jsonl /app/exports/lexicon.jsonl
COPY results/parallel_corpus.jsonl /app/results/parallel_corpus.jsonl
COPY results/grammar_reference.json /app/results/grammar_reference.json

# Run unprivileged; /data is the only writable path (feedback ledger volume).
RUN groupadd --gid 10001 app \
 && useradd --uid 10001 --gid app --create-home app \
 && mkdir -p /data \
 && chown app:app /data
USER app

ENV PORT=8080 \
    HOST=0.0.0.0 \
    HARAR_FEEDBACK_PATH=/data/translate_suggestions.jsonl

EXPOSE 8080

# urllib instead of curl: the slim image has no curl, and /health is the same
# endpoint the tunnel and the deploy workflow probe.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"

# waitress is the production server the README documents; --call uses the factory.
CMD ["waitress-serve", "--call", "--host=0.0.0.0", "--port=8080", "apps.translate.harar_web.server:create_app"]
