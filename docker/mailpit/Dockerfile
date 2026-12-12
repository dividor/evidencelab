# Mailpit, which catches the local development stack's emails
# (docker-compose.yml). No deployment runs it.
#
# The official image lags behind Alpine's fixes: on 5 December 2026
# axllent/mailpit:v1.34.1 had 7 high findings with a fix (openssl and
# BusyBox). This build applies Alpine's updates. CI scans it (container-scan)
# and fails on any high or critical finding that has a fix.
#
# `mailpit version` asks GitHub for the latest release unless told not to,
# and the build fails when GitHub refuses (its rate limit failed the daily
# scan on 6 December 2026), so the check stays offline.
#
# The base image is pinned by digest. Dependabot proposes new ones
# (.github/dependabot.yml).
FROM axllent/mailpit:v1.34.1@sha256:1c0beb8db617aa61841cfcbb166529a6c246f606059038e3b0bf08d609fbfb3d
RUN apk upgrade --no-cache \
    && /mailpit version --no-release-check
