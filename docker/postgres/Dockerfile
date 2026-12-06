# PostgreSQL 16 with pgvector, for docker-compose.prod.yml, docker-compose.yml
# and docker-compose.hub.yml. Cloud deployments use their provider's managed
# PostgreSQL instead.
#
# The official pgvector image lags behind the fixes it needs: on 5 December
# 2026 pgvector/pgvector:0.8.7-pg16-bookworm had 1 critical and 32 high
# findings with a fix (Debian's PAM, zlib and zstd, and gosu compiled with Go
# 1.24.6). This build applies Debian's updates and rebuilds gosu with a current
# Go. CI scans it (container-scan) and fails on any high or critical finding
# that has a fix.
#
# It stays on Debian 12 (bookworm). A database keeps the sort order of the C
# library it was created with: evidencelab.ai's database was created on
# bookworm (glibc 2.36), and moving it to Debian 13's glibc 2.41 could leave
# its text indexes in the wrong order. Change the Debian release only with a
# reindex plan.
#
# Base images are pinned by digest. Dependabot proposes new ones
# (.github/dependabot.yml).

# gosu, the tool the image's start script uses to drop from root to the
# postgres user, rebuilt from its source with a current Go.
FROM golang:1.27.4-bookworm@sha256:ce59b41415e2524ae99926fe1f37ce48ba8c194dcbd2a56a65436cdcefa2bd34 AS gosu
ARG GOSU_VERSION=1.20
RUN git clone --depth 1 --branch "${GOSU_VERSION}" https://github.com/tianon/gosu.git /src/gosu
WORKDIR /src/gosu
RUN CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o /out/gosu . \
    && /out/gosu --version

FROM pgvector/pgvector:0.8.7-pg16-bookworm@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f
# Debian's security fixes that the base image doesn't have yet.
RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/*
COPY --from=gosu /out/gosu /usr/local/bin/gosu
RUN gosu nobody true \
    && postgres --version
