# Qdrant, the vector database, for every deployment that runs its own:
# the compose files, and the virtual machine the AWS, Azure and Google Cloud
# templates create when qdrant_url is empty.
#
# The official image lags behind the fixes it needs: on 5 December 2026
# qdrant/qdrant:v1.19.2 had 3 critical and 45 high findings with a fix, in
# Debian packages and in the packages of Qdrant's web dashboard. This build
# applies Debian's updates and removes the dashboard, which Evidence Lab
# doesn't use (it talks to Qdrant's API only). CI scans it (container-scan)
# and fails on any high or critical finding that has a fix.
#
# Upgrading Qdrant: move one minor version at a time (1.18 to 1.19, then
# 1.19 to 1.20). Qdrant converts its storage on start and supports upgrades
# from the previous minor version only.
#
# The base image is pinned by digest. Dependabot proposes new ones
# (.github/dependabot.yml).
FROM qdrant/qdrant:v1.19.2@sha256:b7b0444c4c351c970b98e90a6f89c2ee4287c65b44e52b4cb503fa5b2aa927ad
# The web dashboard (static/) and its own package list go; Qdrant is told not
# to look for it.
ENV QDRANT__SERVICE__ENABLE_STATIC_CONTENT=false
RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/* /qdrant/static \
    && /qdrant/qdrant --version
