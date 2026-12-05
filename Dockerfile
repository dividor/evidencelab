# Evidence Lab Python image: API, MCP server and pipeline.
#
# Targets:
#   runtime  what production runs and what is published to Docker Hub and GHCR.
#   test     runtime plus Chromium and Playwright's browser, for the integration
#            tests (tests/integration/test_pipeline_ui.py) and the dev stack.
#
# BuildKit builds only the stages the chosen target needs, so `--target runtime`
# never downloads the test browsers.
#
# Base images are pinned by digest, so a build uses exactly the image that was
# scanned. Dependabot proposes new digests (.github/dependabot.yml), and the
# weekly CI run scans them.

# Assemble the MCP App without Node or network access at runtime.
FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS heatmapper-app
WORKDIR /build
COPY mcp_server/resources/heatmap/package*.json ./
RUN npm ci --legacy-peer-deps --ignore-scripts
COPY mcp_server/resources/heatmap/build.mjs mcp_server/resources/heatmap/index.html mcp_server/resources/heatmap/view.js ./
RUN npm run build
COPY ui/frontend/public/logo.png /build/dist/logo.png

# Stage 1: system packages and Python dependencies shared by every target
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base

# LibreOffice converts Word and spreadsheet files. The font packages stay
# here because LibreOffice uses installed fonts when it renders documents.
# There is no Tesseract and no git: Docling's OCR picks ocrmac, RapidOCR or
# EasyOCR (never Tesseract), and nothing in the image runs git. Removing them
# took the image's high and critical findings that Debian has not fixed from
# 104 to 86 (measured 5 December 2026).
# postgresql-client gives psql and pg_restore to the cloud restore task
# (scripts/sync/db/restore_from_s3.py), which loads a database export from
# inside the deployment's network.
# Recommended packages are left out: they added about 390 packages (desktop,
# audio, video and printing libraries) that nothing here uses, each one more
# thing for the image scan to flag. The fonts LibreOffice and poppler used
# from that set are listed by name, so converted documents look the same.
# apt-get upgrade takes Debian's security fixes that the base image doesn't
# have yet: on 3 December 2026 the newest python:3.11-slim (the base image then) still had
# libzstd1 1.5.7+dfsg-1, which the image scan fails, while Debian had the fix.
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
    poppler-utils \
    poppler-data \
    libgl1 \
    libglib2.0-0 \
    libreoffice-writer \
    libreoffice-calc \
    fonts-liberation \
    fonts-noto-color-emoji \
    fonts-liberation-sans-narrow \
    fonts-noto-mono \
    fonts-urw-base35 \
    fonts-droid-fallback \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install all Python dependencies (the expensive part)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY ui/backend/requirements.txt /app/ui/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/ui/backend/requirements.txt

ENV PYTHONPATH=/app

# Stage 2: browsers for the integration tests (never shipped)
FROM base AS test-tools

RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    chromium-driver \
    libatk-bridge2.0-0 \
    libatk1.0-0 \
    libcups2 \
    libdrm2 \
    libgbm1 \
    libnss3 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxkbcommon0 \
    libxrandr2 \
    xdg-utils \
    && rm -rf /var/lib/apt/lists/*

# Playwright's own Chromium build (system deps installed above)
RUN playwright install chromium

ENV CHROME_BIN=/usr/bin/chromium
ENV CHROMEDRIVER_PATH=/usr/bin/chromedriver

# Stage 3: production image (published)
FROM base AS runtime

COPY . .
COPY --from=heatmapper-app /build/dist/ /opt/evidencelab/mcp-apps/
ENV MCP_APP_ASSET_DIR=/opt/evidencelab/mcp-apps

# Ensure /app/data is a directory so bind-mounts work even if the repo has a symlink
RUN rm -rf /app/data && mkdir -p /app/data

CMD ["python", "pipeline/download.py"]

# Stage 4: test image (runtime code plus the test browsers)
FROM test-tools AS test

COPY . .
COPY --from=heatmapper-app /build/dist/ /opt/evidencelab/mcp-apps/
ENV MCP_APP_ASSET_DIR=/opt/evidencelab/mcp-apps

RUN rm -rf /app/data && mkdir -p /app/data

CMD ["python", "pipeline/download.py"]
