FROM node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS builder
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run lint && npm run build

FROM nginx:1.30.8-alpine3.24@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3 AS runtime
ARG RADH_VERSION=local
ARG RADH_REVISION=unknown
ARG RADH_CREATED=unknown
LABEL org.opencontainers.image.version=${RADH_VERSION} \
      org.opencontainers.image.revision=${RADH_REVISION} \
      org.opencontainers.image.created=${RADH_CREATED}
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
LABEL io.radh.image.variant=staging
COPY deploy/nginx-staging.conf /etc/nginx/servers.conf

# Domyślny obraz jest używany przez Compose lokalny i LAN.
FROM runtime AS local
LABEL io.radh.image.variant=local
COPY deploy/nginx-local.conf /etc/nginx/servers.conf
