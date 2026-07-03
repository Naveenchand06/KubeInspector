"""Kubernetes MCP server connection configuration.

Builds a McpToolset that connects to a kubernetes-mcp-server, providing
the InvestigatorAgent with K8s tools via the Model Context Protocol.

Two transport modes are supported (configured via MCP_K8S_TRANSPORT):
  - stdio (default): Spawns kubernetes-mcp-server as a local subprocess.
  - sse: Connects to a remote MCP server via Server-Sent Events (e.g.,
    a Cloud Run deployment).
"""

import logging
import os

from google.adk.tools.mcp_tool import McpToolset, SseConnectionParams, StdioConnectionParams
from mcp.client.stdio import StdioServerParameters

logger = logging.getLogger(__name__)


def build_k8s_mcp_toolset() -> McpToolset:
    """Build a McpToolset for the Kubernetes MCP server.

    Returns:
        McpToolset configured for either stdio or SSE transport.

    Raises:
        ValueError: If MCP_K8S_TRANSPORT=sse but MCP_K8S_SERVER_URL is not set.
    """
    transport = os.environ.get("MCP_K8S_TRANSPORT", "stdio").lower()

    if transport == "sse":
        server_url = os.environ.get("MCP_K8S_SERVER_URL", "")
        if not server_url:
            raise ValueError(
                "MCP_K8S_SERVER_URL must be set when MCP_K8S_TRANSPORT=sse. "
                "Set it to the URL of your Cloud Run Kubernetes MCP server."
            )
        logger.info("Connecting to K8s MCP server via SSE: %s", server_url)
        return McpToolset(
            connection_params=SseConnectionParams(
                url=server_url,
                timeout=10.0,
            ),
        )

    # Default: stdio — spawn kubernetes-mcp-server as a subprocess.
    # The underlying MCP SDK only forwards a small safe-list of env vars
    # (HOME, LOGNAME, PATH, SHELL, TERM, USER) to a spawned subprocess unless
    # told otherwise, which would silently drop KUBECONFIG,
    # KUBERNETES_SERVICE_HOST/PORT, etc. Pass the full environment through
    # explicitly so the subprocess sees whatever cluster credentials this
    # process was started with (kubeconfig locally, in-cluster ServiceAccount
    # env vars on a cluster, or an explicit KUBECONFIG on a standalone
    # container like Cloud Run).
    command = os.environ.get("MCP_K8S_COMMAND", "uvx")
    args_str = os.environ.get("MCP_K8S_ARGS", "kubernetes-mcp-server")
    args = args_str.split()

    logger.info("Configuring K8s MCP server via stdio: %s %s", command, " ".join(args))
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=command,
                args=args,
                env=os.environ.copy(),
            ),
            timeout=10.0,
        ),
    )
