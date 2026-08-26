#!/usr/bin/env bash
# Apply both deployments and wire them to each other.
#
#   ./deploy/openshift/deploy.sh <registry>/calltrees 1.0.0
#
# The wiring is the part worth automating: the UI needs the backend's Route
# host, which does not exist until the Route does, and the backend needs the
# UI's origin to allow it through CORS. Both are read back from the cluster
# after the manifests land rather than being typed in twice.
#
# Idempotent: run it again after a rebuild and it re-points the images and
# restarts the two deployments.
set -euo pipefail

REPO="${1:-}"
TAG="${2:-latest}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -z "$REPO" ]; then
    echo "usage: $0 <image-repository> [tag]" >&2
    echo "   e.g. $0 image-registry.openshift-image-registry.svc:5000/calltrees 1.0.0" >&2
    exit 2
fi

command -v oc >/dev/null || { echo "oc is not on PATH" >&2; exit 1; }

echo "==> applying manifests"
oc apply -f "$HERE/backend.yaml"
oc apply -f "$HERE/frontend.yaml"

echo "==> pointing at ${REPO}-{backend,frontend}:${TAG}"
oc set image deploy/calltrees-backend  "backend=${REPO}-backend:${TAG}"
oc set image deploy/calltrees-frontend "frontend=${REPO}-frontend:${TAG}"

api_host=$(oc get route calltrees-backend -o jsonpath='{.spec.host}')
ui_host=$(oc get route calltrees -o jsonpath='{.spec.host}')

echo "==> UI  -> https://${api_host}/api"
oc set env deploy/calltrees-frontend "CALLTREES_API_BASE=https://${api_host}/api"

echo "==> API allows https://${ui_host}"
oc set env deploy/calltrees-backend "CALLTREES_CORS_ORIGINS=https://${ui_host}"

echo "==> waiting for both to roll out"
oc rollout status deploy/calltrees-backend  --timeout=180s
oc rollout status deploy/calltrees-frontend --timeout=180s

echo
echo "UI   https://${ui_host}"
echo "API  https://${api_host}/api/health   (docs at /docs)"
