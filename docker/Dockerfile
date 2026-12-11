# Sandbox image for ws_run_command (developer and tester agents).
# Python slim base + Node.js (npx) + headless Chromium via Playwright.
#
# Everything is installed at build time: containers run with --network none,
# so pip install / npm install / npx downloads will NOT work at test time.
#
# Build:  docker build -t harness-runner:latest docker/
# Use:    set HARNESS_DOCKER_IMAGE=harness-runner:latest (done in .mcp.json)

FROM python:3.12-slim-bookworm

ARG NODE_MAJOR=22
# Keep the Python and Node Playwright versions equal so both use the same Chromium build.
ARG PLAYWRIGHT_VERSION=1.52.0

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    NODE_PATH=/usr/lib/node_modules \
    NPM_CONFIG_UPDATE_NOTIFIER=false \
    NPM_CONFIG_FUND=false \
    NPM_CONFIG_AUDIT=false

# Node.js LTS from NodeSource (provides node, npm, npx).
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
 && curl -fsSL https://deb.nodesource.com/setup_${NODE_MAJOR}.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && rm -rf /var/lib/apt/lists/*

# Python test tooling + Playwright, then Chromium and its system libraries.
RUN pip install \
        "playwright==${PLAYWRIGHT_VERSION}" \
        pytest \
        pytest-playwright \
 && playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

# Node test tooling, installed globally so `npx playwright test` works offline.
RUN npm install -g "@playwright/test@${PLAYWRIGHT_VERSION}" \
 && npm cache clean --force

# Stable path to the browser for tools that look for CHROME_BIN (Karma, Puppeteer, Selenium).
RUN ln -s "$(find /ms-playwright -path '*chrome-linux/chrome' -type f | head -n 1)" /usr/local/bin/chromium \
 && chmod -R a+rX /ms-playwright "$(npm root -g)" \
 && chromium --headless=new --no-sandbox --disable-gpu --dump-dom about:blank > /dev/null
ENV CHROME_BIN=/usr/local/bin/chromium

# Containers run as 65534:65534 with HOME=/tmp and a read-only root (see runtime/workspace.py).
WORKDIR /workspace
CMD ["/bin/sh"]
