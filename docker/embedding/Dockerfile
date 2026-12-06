# Evidence Lab embedding server (server.py): one sentence-transformers model
# (INFINITY_MODEL_ID) on port 7997, CPU only, for amd64 and arm64.
#
# It replaces the michaelf34/infinity image. That image ships high and critical
# advisories that have fixes, and infinity can't run on the transformers
# releases that fix them. It keeps infinity's interface, so every deployment
# runs it unchanged: the entrypoint is infinity_emb (ECS, Container Apps and
# Cloud Run pass only "v2"), infinity_emb is on PATH for the compose files'
# shell commands, curl is there for their health checks, and models are cached
# in HF_HOME=/app/.cache/huggingface.

# Installs the Python packages into /app/.venv. pip is removed afterwards:
# the server doesn't need it, and every pip release lists an old setuptools
# in pip/_vendor/vendor.txt, which image scanners report.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /app/.venv \
    && /app/.venv/bin/pip install --upgrade pip \
    && /app/.venv/bin/pip install -r /tmp/requirements.txt \
    && /app/.venv/bin/pip check \
    && /app/.venv/bin/python -c "import sys, torch; print('torch', torch.__version__); sys.exit(0 if torch.__version__.endswith('+cpu') and torch.version.cuda is None else 'torch is not the CPU-only build')" \
    && /app/.venv/bin/pip uninstall -y pip

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# INFINITY_HOST: the server listens on every address inside its container;
# the compose files publish its port on the host's own address only.
ENV PYTHONUNBUFFERED=1 \
    HF_HOME=/app/.cache/huggingface \
    INFINITY_HOST=0.0.0.0 \
    PATH=/app/.venv/bin:$PATH

# Current operating-system packages, plus curl for the health checks. The
# base image's own pip is removed too, as above.
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall --root-user-action=ignore -y pip

COPY --from=build /app/.venv /app/.venv
COPY server.py /app/server.py
# infinity_emb is the name every deployment starts; embedding-server is the
# same command under its own name.
RUN printf '#!/bin/sh\nexec python /app/server.py "$@"\n' > /app/.venv/bin/embedding-server \
    && chmod 755 /app/.venv/bin/embedding-server \
    && ln -s embedding-server /app/.venv/bin/infinity_emb

WORKDIR /app
RUN useradd --create-home --uid 1000 embedding \
    && mkdir -p "$HF_HOME" \
    && chown -R embedding:embedding /app/.cache
USER 1000:1000

EXPOSE 7997
ENTRYPOINT ["infinity_emb"]
CMD ["v2"]
