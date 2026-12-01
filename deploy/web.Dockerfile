ARG NODE_IMAGE=node:22.23.5-bookworm-slim
ARG NGINX_IMAGE=nginx:1.30.6-alpine3.24
FROM ${NODE_IMAGE} AS builder
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run lint && npm run build

FROM ${NGINX_IMAGE} AS runtime
COPY --from=builder /build/dist/ /usr/share/nginx/html/
COPY deploy/nginx.conf /etc/nginx/nginx.conf
COPY deploy/nginx-app.conf /etc/nginx/nginx-app.conf
COPY deploy/proxy-backend.conf /etc/nginx/proxy-backend.conf
COPY deploy/security-headers.conf /etc/nginx/security-headers.conf
USER 101:101
# Bez skryptów startowych modyfikujących konfigurację na read-only filesystem.
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]

FROM runtime AS staging
COPY deploy/nginx-staging.conf /etc/nginx/servers.conf

# Domyślny obraz jest używany przez Compose lokalny i LAN.
FROM runtime AS local
COPY deploy/nginx-local.conf /etc/nginx/servers.conf
