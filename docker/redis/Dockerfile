# Redis, the task queue of the local development stack (docker-compose.yml).
# No deployment runs it.
#
# The official image lags behind Alpine's fixes: on 5 December 2026
# redis:7-alpine had 7 high findings with a fix (openssl and BusyBox). This
# build applies Alpine's updates. CI scans it (container-scan) and fails on any
# high or critical finding that has a fix.
#
# The base image is pinned by digest. Dependabot proposes new ones
# (.github/dependabot.yml).
FROM redis:7.4.12-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
RUN apk upgrade --no-cache \
    && redis-server --version
