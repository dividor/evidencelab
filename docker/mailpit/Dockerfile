# Mailpit, which catches the local development stack's emails
# (docker-compose.yml). No deployment runs it.
#
# The official image lags behind Alpine's fixes: on 5 December 2026
# axllent/mailpit:v1.34.1 had 7 high findings with a fix (openssl and
# BusyBox). This build applies Alpine's updates. CI scans it (container-scan)
# and fails on any high or critical finding that has a fix. v1.35.1 replaces
# v1.34.1, whose mailpit binary was built with Go 1.27.4 and
# golang.org/x/net v0.63.0, both with a high advisory from 17 December 2026.
#
# `mailpit version` asks GitHub for the latest release unless told not to,
# and the build fails when GitHub refuses (its rate limit failed the daily
# scan on 6 December 2026), so the check stays offline.
#
# The base image is pinned by digest. Dependabot proposes new ones
# (.github/dependabot.yml).
FROM axllent/mailpit:v1.35.1@sha256:1f1a10999bb1ff72519f4d2693b1e08d878dd90f3beeb6abb5ecf1889f960721
RUN apk upgrade --no-cache \
    && /mailpit version --no-release-check
