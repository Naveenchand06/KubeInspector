# syntax=docker/dockerfile:1.7
#
# Supply-chain notes (docs/design-v2.md, finding 8):
# * Every base image is pinned by multi-arch index digest (Renovate/Dependabot bump them).
# * Python deps come from uv.lock (--frozen): exact versions + hashes.
# * kubernetes-mcp-server is built from a pinned upstream commit, with a patched Go
#   toolchain and golang.org/x/net: the v0.2.0 release binary has known HIGH CVEs in both.
#   Go back to the sha256-verified release binary once upstream ships a patched one.
#   (v0.1 used the PyPI wrapper, which downloads an unpinned binary at runtime.)
# * The runtime stage installs Debian security updates, because the official base image
#   lags behind them, and has no pip/setuptools/wheel.

ARG PYTHON_IMAGE=python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1

# ---------------------------------------------------------------- deps/build --
FROM ${PYTHON_IMAGE} AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project --extra all
COPY kubeinspector ./kubeinspector
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --extra all

# ------------------------------------------------- kubernetes-mcp-server binary --
# Runs on the build machine and cross-compiles, so arm64 needs no emulation here.
FROM --platform=$BUILDPLATFORM golang:1.26.12-bookworm@sha256:3b99e9aac875be108f84977411858dff8155b1ee26f154a4c025139f7b3353ff AS mcp
ARG TARGETOS TARGETARCH
ARG MCP_VERSION=0.2.0
ARG MCP_COMMIT=9d0816dbade31431162922a6513c78d78791b559
ARG XNET_VERSION=0.64.0
ENV CGO_ENABLED=0 GOTOOLCHAIN=local
WORKDIR /src
# Fetching by commit hash: git verifies the content, and a moved tag has no effect.
RUN git init -q . \
 && git fetch -q --depth 1 https://github.com/containers/kubernetes-mcp-server.git "$MCP_COMMIT" \
 && git checkout -q FETCH_HEAD
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    go get "golang.org/x/net@v${XNET_VERSION}" \
 && pkg="$(go list -m)/pkg/version" \
 && GOOS="$TARGETOS" GOARCH="$TARGETARCH" go build -trimpath \
      -ldflags "-s -w -X '$pkg.CommitHash=$MCP_COMMIT' -X '$pkg.Version=v$MCP_VERSION' -X '$pkg.BinaryName=kubernetes-mcp-server'" \
      -o /out/kubernetes-mcp-server ./cmd/kubernetes-mcp-server

# --------------------------------------------------------------------- runtime --
FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="KubeInspector" \
      org.opencontainers.image.description="Secure, read-only-by-default Kubernetes diagnosis agent" \
      org.opencontainers.image.source="https://github.com/Naveenchand06/KubeInspector" \
      org.opencontainers.image.licenses="Apache-2.0"

RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && python -m pip uninstall -y --root-user-action=ignore setuptools wheel packaging pip

# Fixed numeric UID/GID so Kubernetes can verify runAsNonRoot.
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid 10001 --home-dir /home/app --create-home --shell /usr/sbin/nologin app

COPY --from=builder /app/.venv /app/.venv
COPY --from=mcp /out/kubernetes-mcp-server /usr/local/bin/kubernetes-mcp-server

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/app \
    TMPDIR=/tmp \
    MCP_K8S_TRANSPORT=stdio \
    MCP_K8S_COMMAND=/usr/local/bin/kubernetes-mcp-server

USER 10001:10001
WORKDIR /home/app
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"]

ENTRYPOINT ["kubeinspector"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8080"]
