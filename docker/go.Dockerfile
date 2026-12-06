# Shared base image 2/3: ar-base-go:1.26-alpine
FROM golang:1.26-alpine

ENV CGO_ENABLED=1 \
    HOME=/tmp \
    TMPDIR=/tmp \
    GOCACHE=/cache/go-build \
    GOPATH=/cache/gopath

RUN apk add --no-cache git gcc musl-dev ca-certificates \
    && addgroup -g 65532 -S aruser \
    && adduser -u 65532 -S -G aruser -h /tmp -s /sbin/nologin aruser \
    && mkdir -p /workspace /cache/go-build /cache/gopath \
    && chown -R 65532:65532 /workspace /cache

WORKDIR /workspace
USER 65532:65532
