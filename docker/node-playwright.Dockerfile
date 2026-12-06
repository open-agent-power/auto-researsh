# Shared base image 3/3: ar-base-node-playwright:22-bookworm
FROM mcr.microsoft.com/playwright:v1.52.0-noble

ENV NODE_ENV=test \
    HOME=/tmp \
    TMPDIR=/tmp \
    npm_config_cache=/cache/npm

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 65532 aruser \
    && useradd --uid 65532 --gid 65532 --home-dir /tmp --shell /usr/sbin/nologin aruser \
    && mkdir -p /workspace /cache/npm \
    && chown -R 65532:65532 /workspace /cache

WORKDIR /workspace
USER 65532:65532
