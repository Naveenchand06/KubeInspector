# syntax=docker/dockerfile:1.7
#
# Supply-chain notes (docs/design-v2.md, finding 8):
# * Every base image is pinned by multi-arch index digest (Renovate/Dependabot bump them).
# * Python deps come from uv.lock (--frozen): exact versions + hashes.
# * kubernetes-mcp-server is a pinned release binary verified by sha256. v0.1 used the
#   PyPI wrapper, which downloads an unpinned binary from GitHub *at runtime*: that
#   breaks under readOnlyRootFilesystem and bypasses image scanning/signing.

ARG PYTHON_IMAGE=python:3.11-slim-bookworm@sha256:721dc13fd1be0a771e54b72097634291d628d0007dee9da777e2ce676a9c998f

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
FROM ${PYTHON_IMAGE} AS mcp
ARG TARGETARCH
ARG MCP_VERSION=0.2.0
ARG MCP_SHA256_AMD64=cac9b4475bc94d2ba40041b9c1fc828459ad8bbc77c8b1d3804f4ed6a3ef2e61
ARG MCP_SHA256_ARM64=72b1c54c4781d291451daac7bde86b1aa3a1a6754563f4e0531e875c593f3705
RUN python - <<'EOF'
import hashlib, os, urllib.request
arch = os.environ["TARGETARCH"]
expected = {"amd64": os.environ["MCP_SHA256_AMD64"], "arm64": os.environ["MCP_SHA256_ARM64"]}[arch]
url = (f"https://github.com/containers/kubernetes-mcp-server/releases/download/"
       f"v{os.environ['MCP_VERSION']}/kubernetes-mcp-server-linux-{arch}")
data = urllib.request.urlopen(url, timeout=120).read()
actual = hashlib.sha256(data).hexdigest()
if actual != expected:
    raise SystemExit(f"sha256 mismatch for {url}: {actual} != {expected}")
os.makedirs("/out", exist_ok=True)
with open("/out/kubernetes-mcp-server", "wb") as fh:
    fh.write(data)
os.chmod("/out/kubernetes-mcp-server", 0o755)
EOF

# --------------------------------------------------------------------- runtime --
FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="KubeInspector" \
      org.opencontainers.image.description="Secure, read-only-by-default Kubernetes diagnosis agent" \
      org.opencontainers.image.source="https://github.com/Naveenchand06/KubeInspector" \
      org.opencontainers.image.licenses="Apache-2.0"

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
