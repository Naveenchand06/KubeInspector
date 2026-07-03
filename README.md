# KubeInspector

**An AI agent that debugs your Kubernetes cluster for you.**

KubeInspector is a lightweight troubleshooting agent that talks to your
cluster over the **Model Context Protocol (MCP)**, reasons about what it
finds using **Gemini + Google's Agent Development Kit (ADK)**, and leans on a
library of **debugging skills** (playbooks for CrashLoopBackOff,
ImagePullBackOff, OOMKilled, stuck rollouts, and more) to go from "something's
wrong" to a root cause and a fix — in plain English.

## Capstone project — Kaggle 5-Day AI Agents Intensive (Vibe Coding)

This is my solo capstone for Kaggle's **5-Day AI Agents Intensive: Vibe
Coding Course with Google**, submitted under the **Agents for Business**
track — an agent that solves a real, everyday enterprise problem: figuring
out why something broke in a Kubernetes cluster, without the usual manual
`kubectl` dance.

The course covered agent fundamentals and vibe coding, tools & skills,
agent security & evaluation, and production-grade development practices for
agentic apps built with ADK, Google AI Studio, and Gemini models —
KubeInspector is where all four of those came together: a multi-agent ADK
workflow, a live MCP-based toolset, a dynamic agent-skills library, and a
deployable, environment-aware production build.

You ask it a question like *"why is checkout-service crashing?"*, and it:

1. Figures out what kind of question you're asking,
2. Goes and looks at your cluster (pods, logs, events, nodes, deployments...),
3. Recognizes the failure pattern and pulls in the right debugging playbook,
4. Comes back with a specific root cause and a concrete fix.

No dashboards, no `kubectl` incantations to memorize, no YAML archaeology.

## Why this exists

Kubernetes troubleshooting usually means the same repetitive dance: list pods,
guess the full pod name, check status, read logs, check events, cross-reference
a Deployment, maybe check a Service's endpoints — and the whole time you're
mentally pattern-matching "0/1 Running + 1 restart" or "ImagePullBackOff"
against knowledge you've built up from experience. KubeInspector encodes that
experience as **skills** the agent can reach for the moment it recognizes the
pattern, and lets an LLM do the tool-chaining and log-reading for you.

## What makes it tick

- **Google ADK 2.0** orchestrates a tiny two-agent workflow (Triage →
  Investigate) on top of **Gemini**.
- **A real Kubernetes MCP server** ([`kubernetes-mcp-server`](https://pypi.org/project/kubernetes-mcp-server/))
  gives the agent live, read-and-write tools against your cluster — pods,
  logs, events, deployments, services, nodes, exec, scaling, and more —
  without a single hand-written Kubernetes API call in this repo.
- **Dynamic debugging skills** — a small playbook library the Investigator
  agent queries *at runtime*, only when it spots a matching symptom, instead
  of stuffing every failure mode into the system prompt up front.
- **Environment-aware cluster access** — run it on your laptop and it uses
  your `kubeconfig`; run it inside a cluster (as a Deployment, in CI, wherever)
  and it transparently picks up the ServiceAccount token and API endpoint
  Kubernetes injects into every pod. Same code, zero config switch.
- **A genuinely lightweight UI** — one static HTML file, vanilla JS, no
  frontend framework or build step, streaming the agent's tool calls and
  answer live over Server-Sent Events.

## Architecture, in one picture

```
 Browser (static/index.html)
        │  POST /api/investigate   (prompt)
        ▼
 FastAPI (app/main.py, app/api/routes.py)
        │  SSE stream: tool_start / tool_end / text / done
        ▼
 ADK Workflow  (app/agents/workflow.py)
        │
        ├─▶ TriageAgent          classifies the question into structured JSON
        │                        (query_type, resource_name, namespace, ...)
        │
        └─▶ InvestigatorAgent    does the actual detective work, using:
               │
               ├─ K8s MCP Toolset   → kubernetes-mcp-server (pods, logs,
               │                      events, deployments, services, nodes...)
               │
               └─ Debugging Skills → list_debugging_skills() / get_debugging_skill()
                                      (CrashLoopBackOff, ImagePullBackOff,
                                      Pending pod, OOMKilled, failing probes,
                                      Service w/ no endpoints, stuck rollout,
                                      Pending PVC, NotReady node...)
```


## Quick start (local)

Requirements: Python 3.11+, [`uv`](https://docs.astral.sh/uv/) (for `uvx`), and
a working `kubeconfig` pointing at a cluster (a local `kind`/`docker-desktop`/
`minikube` cluster is perfect for trying it out).

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure your Gemini API key
cp .env.example .env
# edit .env and set GOOGLE_API_KEY (get one at https://aistudio.google.com/app/apikey)

# 3. Run it
uvicorn app.main:app --reload --port 8080
```

Open http://localhost:8080 and ask it something like *"list all pods across
all namespaces"* or *"why is my-broken-pod crashing?"*.

By default KubeInspector spawns `kubernetes-mcp-server` as a local subprocess
via `uvx` (`MCP_K8S_TRANSPORT=stdio`), which talks to whatever cluster your
current kubeconfig context points at.

## Running in a cluster

The included `Dockerfile` builds a slim, non-root image with
`kubernetes-mcp-server` bundled in. Deploy it as a normal Deployment with a
ServiceAccount that has read (and optionally write) RBAC permissions on the
resources you want it to inspect — no code changes, no extra environment
variables required. The MCP server picks up the in-cluster ServiceAccount
token and API server address automatically.

For a decoupled setup (e.g. a shared MCP server running on Cloud Run), set
`MCP_K8S_TRANSPORT=sse` and `MCP_K8S_SERVER_URL` instead.

## Project layout

```
app/
  main.py                          FastAPI entrypoint, serves the static UI
  api/routes.py                    POST /api/investigate — SSE streaming endpoint
  core/config.py                   env-driven settings (model name, log level)
  core/mcp_config.py               builds the K8s MCP toolset (stdio or SSE)
  agents/triage_agent.py           classifies the user's question
  agents/investigator_agent.py     does the investigation, owns the tools
  agents/workflow.py               wires Triage → Investigator as an ADK Workflow
  agents/skills/
    k8s_debugging_skills.py        the playbook library + its two ADK tools
static/index.html                  the entire frontend
```

## A note on the "skills"

The debugging skills aren't a fixed script the agent blindly follows — they're
reference material it consults once it has *evidence* (a pod phase, a
container's waiting/terminated reason, a Warning event) that points at a known
failure class. The agent still does the actual investigation itself, calling
real MCP tools against your real cluster; the skill just tells it which tool
to reach for next and how to read the result, the way a runbook would for a
human on-call engineer.
