# Backend image.
#
# Build from the repository root:  docker build -t calltrees-api .

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first, so edits to source do not re-run the install layer.
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY src/ /app/src/

# Imported from source; no build step, no packaging dance.
ENV PYTHONPATH=/app/src \
    CALLTREES_HOST=0.0.0.0 \
    CALLTREES_REGISTRY=/app/config/providers.json \
    CALLTREES_LOG_FORMAT=json

RUN useradd --create-home --uid 10001 calltrees
USER calltrees

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).status==200 else 1)"

CMD ["python", "/app/src/main.py"]
