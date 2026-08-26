#!/bin/sh
# Turn environment into the two files that differ per deployment, then hand
# over to nginx.
#
# The UI image is built once and rolled into whichever namespace wants it, so
# nothing about WHERE the backend is may be baked in:
#
#   CALLTREES_API_BASE   what the browser calls. Empty (the default) means
#                        same origin -- the page calls /api on the host that
#                        served it. Set it to the backend's own URL when the
#                        two have separate Routes and the browser talks to it
#                        directly; that origin then has to appear in the
#                        backend's CALLTREES_CORS_ORIGINS.
#   CALLTREES_API_KEY    sent as X-API-Key, for a deployment that sets one.
#                        This reaches the browser, so it is a shared key for a
#                        closed network rather than a secret.
#   BACKEND_URL          when set, nginx also proxies /api to it -- the
#                        one-Route topology. Unset, the proxy block is left
#                        out entirely, because nginx refuses to start if it
#                        cannot resolve an upstream it was told about.
#   UI_PORT              the port to listen on. 8080, and above 1024 for a
#                        reason: an arbitrary UID cannot bind a privileged one.
set -eu

UI_PORT="${UI_PORT:-8080}"
API_BASE="${CALLTREES_API_BASE:-}"
API_KEY="${CALLTREES_API_KEY:-}"

# --- what the page reads before the bundle --------------------------------
escape() { printf '%s' "$1" | sed -e "s/\\\\/\\\\\\\\/g" -e "s/'/\\\\'/g"; }

cat > /usr/share/nginx/html/config.js <<CONFIG
/* Written at container start-up from the environment -- see
   frontend/docker-entrypoint.sh. Editing this file inside a running container
   is pointless: the next start overwrites it. */
window.__CALLTREES__ = {
  apiBase: '$(escape "$API_BASE")',
  apiKey: '$(escape "$API_KEY")',
};
CONFIG

# --- the server block -----------------------------------------------------
conf=/etc/nginx/conf.d/default.conf
proxy=""
if [ -n "${BACKEND_URL:-}" ]; then
    proxy=$(UI_PORT="$UI_PORT" BACKEND_URL="$BACKEND_URL" \
        envsubst '${BACKEND_URL}' < /etc/nginx/templates/api-proxy.conf.template)
fi

# The proxy block belongs inside the server, so it goes in just before the
# last closing brace of the rendered template.
UI_PORT="$UI_PORT" envsubst '${UI_PORT}' \
    < /etc/nginx/templates/default.conf.template > "$conf"
if [ -n "$proxy" ]; then
    printf '%s\n' "$proxy" >> "$conf.api"
    # splice: everything up to the final "}", the proxy, then the "}"
    head -n -1 "$conf" > "$conf.tmp"
    cat "$conf.api" >> "$conf.tmp"
    printf '}\n' >> "$conf.tmp"
    mv "$conf.tmp" "$conf"
    rm -f "$conf.api"
fi

# One line saying what this container decided, because the two settings that
# vary per deployment are exactly the two worth seeing in a pod's first log.
echo "calltrees-ui: listening on ${UI_PORT}," \
     "apiBase='${API_BASE:-(same origin)}'," \
     "api proxy ${BACKEND_URL:+->} ${BACKEND_URL:-off}"

# No pid override: the image already hands /run to group 0, so nginx writes
# its own default pid file, and setting it here as well is a duplicate
# directive that nginx refuses to start on.
exec nginx -g "daemon off;"
