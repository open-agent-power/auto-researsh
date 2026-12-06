# Shared base image 1/3: ar-base-python:3.12-slim
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    TMPDIR=/tmp

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 65532 aruser \
    && useradd --uid 65532 --gid 65532 --home-dir /tmp --shell /usr/sbin/nologin aruser \
    && mkdir -p /workspace /cache \
    && chown -R 65532:65532 /workspace /cache

WORKDIR /workspace
USER 65532:65532
