# Caddy, the HTTPS front door of docker-compose.prod.yml.
#
# The official image lags behind the fixes it needs: on 5 December 2026
# caddy:2.11.9-alpine had 8 high findings with a fix (Alpine's openssl and
# BusyBox, and golang.org/x/net v0.60.0 compiled into the caddy binary). This
# build rebuilds the same Caddy release with a current Go and x/net, and
# applies Alpine's updates. CI scans it (container-scan) and fails on any high
# or critical finding that has a fix.
#
# Base images are pinned by digest. Dependabot proposes new ones
# (.github/dependabot.yml); the Caddy version follows the caddy image's tag.

# The official image: its Caddy release, files and settings.
FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0 AS upstream

# Rebuild that release of Caddy with a current Go toolchain.
FROM golang:1.27.4-alpine3.24@sha256:70bd7ddea8b6cbe5d6943cde279d6b67feb10cc924fb9100d1d8757c1575b280 AS build
# xcaddy builds Caddy from source. x/net is raised to the first version
# without the advisories found in v0.60.0; raise it again when the scan asks.
ARG XCADDY_VERSION=v0.4.7
ARG X_NET_VERSION=v0.63.0
COPY --from=upstream /usr/bin/caddy /tmp/caddy-upstream
SHELL ["/bin/ash", "-eo", "pipefail", "-c"]
RUN go install "github.com/caddyserver/xcaddy/cmd/xcaddy@${XCADDY_VERSION}" \
    && caddy_version="$(/tmp/caddy-upstream version | cut -d' ' -f1)" \
    && echo "Rebuilding Caddy ${caddy_version}" \
    && CGO_ENABLED=0 xcaddy build "${caddy_version}" \
        --output /usr/bin/caddy \
        --replace "golang.org/x/net=golang.org/x/net@${X_NET_VERSION}" \
    && /usr/bin/caddy version

FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
# Alpine's security fixes that the base image doesn't have yet.
RUN apk upgrade --no-cache
COPY --from=build /usr/bin/caddy /usr/bin/caddy
RUN caddy version
