# The UI image: build the SPA, then serve it as static files.
#
#   docker build -t calltrees-frontend ./frontend
#
# Two things about this image are decided by where it runs rather than by
# taste, and both are OpenShift's rules:
#
#   * it runs as an ARBITRARY UID in group 0, so every path nginx writes --
#     its caches, its rendered config, its pid -- has to be writable by the
#     root GROUP rather than by a named user;
#   * it listens on 8080, because that UID cannot bind a privileged port.
#
# And one thing is decided by the deployment topology: the address of the
# backend is NOT baked in. docker-entrypoint.sh writes it into the page at
# start-up, so this exact image works in any namespace -- see that file.

FROM node:20-alpine AS build

WORKDIR /app

COPY package.json package-lock.json* ./
RUN npm ci || npm install

COPY . .
RUN npm run build

# ---------------------------------------------------------------------------

FROM nginx:1.27-alpine

# envsubst, for rendering the config templates at start-up.
RUN apk add --no-cache gettext

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx/ /etc/nginx/templates/
COPY docker-entrypoint.sh /docker-entrypoint-calltrees.sh

ENV UI_PORT=8080

# Everything nginx writes to, handed to group 0 with the owner's rights. The
# html directory is in the list because config.js is written there on every
# start, and /etc/nginx/conf.d because the server block is rendered into it.
RUN chmod +x /docker-entrypoint-calltrees.sh && \
    chgrp -R 0 /usr/share/nginx/html /etc/nginx/conf.d /var/cache/nginx /run && \
    chmod -R g=u /usr/share/nginx/html /etc/nginx/conf.d /var/cache/nginx /run && \
    rm -f /etc/nginx/conf.d/default.conf

USER 1001

EXPOSE 8080

# Our own entrypoint rather than the image's: the stock one runs its scripts
# and drops privileges in ways that assume root, and what has to happen here is
# small enough to read in one screen.
ENTRYPOINT ["/docker-entrypoint-calltrees.sh"]
