# The backend image: the API and the analysis engine.
#
#   docker build -t calltrees-backend ./backend
#
# Built to run under OpenShift's rules, which are stricter than Docker's and
# are the ones worth designing for:
#
#   * the container runs as an ARBITRARY UID in group 0, never the user this
#     file names -- so nothing may depend on a home directory, and everything
#     the process reads must be readable by the root GROUP;
#   * it must not need to write inside the image (it does not: jobs live in
#     memory and nothing here renders to disk);
#   * it listens on 8000, above 1024, because an arbitrary UID cannot bind a
#     privileged port.
#
# `config/` is deliberately NOT copied in. The registry names real hosts and
# the optional service configs carry tokens, so they are mounted -- a ConfigMap
# or Secret in a cluster, a bind mount in compose -- and re-pointing a provider
# is a config change and a restart, never a rebuild.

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
    CALLTREES_PORT=8000 \
    CALLTREES_REGISTRY=/app/config/providers.json \
    CALLTREES_LOG_FORMAT=json

# Group 0 owns everything, with the same rights the owner has: this is what
# makes the image work under a UID the build never heard of.
RUN chgrp -R 0 /app && chmod -R g=u /app

# A number rather than a name, so a cluster that pins runAsUser still matches a
# real identity and `id -u` never fails on a missing passwd entry.
USER 1001

EXPOSE 8000

# For docker/compose. Kubernetes and OpenShift use the probes in the manifests
# (deploy/openshift) instead and ignore this.
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).status==200 else 1)"

CMD ["python", "/app/src/main.py"]
