# nginx with the built admin panel, the built store and the static website; it proxies /api, /media,
# /admin and /static to the Django API. Build context: the repo root (the apps import ../branding and
# ../web-shared, the honeycomb engine both apps draw with, #367).
FROM node:22-alpine AS admin
WORKDIR /src/admin
COPY admin/package.json admin/package-lock.json ./
RUN npm ci
COPY branding/ /src/branding/
COPY web-shared/ /src/web-shared/
COPY admin/ ./
RUN npm run build

FROM node:22-alpine AS store
ARG VITE_TURNSTILE_SITEKEY=""
ARG VITE_WHATSAPP_NUMBER=""
WORKDIR /src/store
COPY store/package.json store/package-lock.json ./
RUN npm ci
COPY branding/ /src/branding/
COPY web-shared/ /src/web-shared/
COPY store/ ./
RUN VITE_TURNSTILE_SITEKEY="$VITE_TURNSTILE_SITEKEY" VITE_WHATSAPP_NUMBER="$VITE_WHATSAPP_NUMBER" npm run build

FROM nginx:1.27-alpine
COPY --from=admin /src/admin/dist /srv/admin
COPY --from=store /src/store/dist /srv/store
COPY website/ /srv/website
COPY deploy/web/proxy_headers.inc /etc/nginx/conf.d/proxy_headers.inc
COPY deploy/web/spa_cache.inc /etc/nginx/conf.d/spa_cache.inc
COPY deploy/web/default.conf.template /etc/nginx/templates/default.conf.template
