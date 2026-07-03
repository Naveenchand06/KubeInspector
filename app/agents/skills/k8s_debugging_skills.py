"""Kubernetes debugging playbooks.

These are plain-function ADK tools, separate from the MCP-provided K8s
tools. The MCP toolset lets the InvestigatorAgent read cluster state
(pods, logs, events, resources); these tools instead give it domain
knowledge about *how to interpret* that state for a given failure
pattern. The agent decides at runtime which playbook (if any) is
relevant and pulls only that one into context, instead of every
failure pattern being baked into the system instruction up front.

Playbooks reference the exact tool names exposed by kubernetes-mcp-server
(pods_get, pods_log, events_list, resources_get, resources_list,
nodes_top, resources_scale, etc.) so the agent can chain them directly.
"""

PLAYBOOKS: dict[str, dict] = {
    "crashloopbackoff": {
        "summary": "Container repeatedly starts, crashes, and is restarted by kubelet.",
        "likely_causes": [
            "Application error or unhandled exception on startup",
            "Missing or misconfigured environment variable / config / secret",
            "Failing dependency (database, downstream service) the app requires at boot",
            "Wrong command/entrypoint or missing file in the image",
            "Liveness probe killing the container before it finishes starting",
        ],
        "diagnostic_steps": [
            "pods_get the pod to confirm restartCount and the exact container "
            "name(s) that are crashing",
            "pods_log with previous=true to read the log from the last crashed instance "
            "(the current instance may not have logged the failure yet)",
            "pods_log without previous to compare current-attempt output",
            "events_list filtered to the pod's namespace/name to see BackOff, Failed, "
            "Unhealthy events and their exact reason/message",
            "If a liveness probe is involved, resources_get the owning Deployment/Pod spec "
            "to check probe initialDelaySeconds/timeoutSeconds/failureThreshold",
        ],
        "resolution_hints": [
            "If logs show a stack trace/config error, that's the root cause "
            "— fix app config/secret.",
            "If probe is too aggressive relative to app startup time, recommend increasing "
            "initialDelaySeconds or failureThreshold.",
            "If a dependency is unreachable, check that service/endpoint separately.",
        ],
    },
    "image_pull_error": {
        "summary": "Container status is ImagePullBackOff or ErrImagePull — "
        "kubelet cannot pull the image.",
        "likely_causes": [
            "Typo in image name or tag; tag/digest does not exist in the registry",
            "Private registry requires imagePullSecrets that are missing or misconfigured",
            "Registry rate limiting or network/DNS egress blocked from the node",
            "Image was deleted/retagged after the pod spec was created",
        ],
        "diagnostic_steps": [
            "pods_get the pod and read status.containerStatuses[].state.waiting.message — it "
            "usually contains the exact registry error (401 Unauthorized, manifest not found, "
            "timeout, etc.)",
            "resources_get the Pod/Deployment spec to confirm the exact image string and "
            "whether imagePullSecrets is set",
            "events_list for the pod to see repeated 'Failed to pull image' / 'Back-off pulling "
            "image' events with the underlying registry response",
        ],
        "resolution_hints": [
            "401/403 -> missing or wrong imagePullSecrets, or expired registry credentials.",
            "manifest unknown/not found -> wrong tag; verify the tag actually exists.",
            "timeout/DNS errors -> node-level network/egress issue, not an app bug.",
        ],
    },
    "pending_pod": {
        "summary": "Pod stays in Pending phase — the scheduler cannot place it on a node.",
        "likely_causes": [
            "Insufficient CPU/memory on any node to satisfy requests",
            "No node matches nodeSelector/affinity/taints-tolerations",
            "PersistentVolumeClaim the pod depends on is not Bound",
            "Pod exceeds a namespace ResourceQuota or LimitRange",
        ],
        "diagnostic_steps": [
            "pods_get the pod and read status.conditions for PodScheduled=False and its message "
            "(this usually states the exact scheduling failure reason)",
            "events_list for the pod to see FailedScheduling events, which list per-node "
            "reasons (Insufficient cpu, node(s) had taint, didn't match affinity, etc.)",
            "nodes_top or nodes_stats_summary to check actual node capacity/allocatable vs usage",
            "If the pod mounts a PVC, resources_get the PersistentVolumeClaim to check its phase",
        ],
        "resolution_hints": [
            "Insufficient resources -> lower requests, add nodes, or scale down other workloads.",
            "Affinity/taint mismatch -> fix nodeSelector/tolerations or the "
            "target node's labels/taints.",
            "PVC Pending -> investigate the storage class/provisioner separately.",
        ],
    },
    "oom_killed": {
        "summary": "Container terminated with reason OOMKilled (exceeded its memory limit).",
        "likely_causes": [
            "memory limit set too low for the application's real working set",
            "Memory leak in the application",
            "Traffic/load spike increasing memory usage beyond the configured limit",
        ],
        "diagnostic_steps": [
            "pods_get the pod and check lastState.terminated.reason == 'OOMKilled' and "
            "exitCode (137) plus restartCount",
            "pods_log with previous=true to see what the app was doing right before it was killed",
            "nodes_top or pods_top to compare actual memory usage against the container's "
            "configured limit",
            "events_list for the pod for corroborating Warning events",
        ],
        "resolution_hints": [
            "If usage is consistently near the limit under normal load, raise the memory limit.",
            "If usage grows unboundedly over the pod's lifetime, suspect a leak in the app itself.",
        ],
    },
    "probe_failures": {
        "summary": "Liveness or readiness probe failing — pod is Running but Unhealthy/NotReady, "
        "or being restarted by the liveness probe.",
        "likely_causes": [
            "App takes longer to become ready than initialDelaySeconds/periodSeconds allow",
            "Probe endpoint/port is wrong or the app doesn't expose it",
            "App is genuinely unhealthy (deadlocked, dependency down, thread pool exhausted)",
        ],
        "diagnostic_steps": [
            "pods_get to read status.containerStatuses[].ready and the probe-related fields "
            "on the container spec (path, port, timing)",
            "events_list for Unhealthy events — the message includes the HTTP status/timeout "
            "the probe received",
            "pods_log to check whether the app logs errors around the same time as probe failures",
            "pods_exec to manually curl/check the probe endpoint from "
            "inside the container, if needed",
        ],
        "resolution_hints": [
            "Timing issues -> increase initialDelaySeconds/timeoutSeconds/failureThreshold.",
            "Wrong endpoint/port -> fix the probe spec via resources_create_or_update.",
            "Genuine app unhealthiness -> treat as an application bug, not a probe config issue.",
        ],
    },
    "service_no_endpoints": {
        "summary": "Service exists but has no endpoints / traffic is not "
        "reaching the intended pods.",
        "likely_causes": [
            "Service selector does not match any pod's labels",
            "Matching pods exist but are not Ready (readiness gates traffic inclusion)",
            "targetPort on the Service does not match the container's actual listening port",
        ],
        "diagnostic_steps": [
            "resources_get the Service to read its selector and targetPort",
            "resources_get the Endpoints/EndpointSlice for that Service (apiVersion v1, kind "
            "Endpoints, or discovery.k8s.io/v1 EndpointSlice) to see if any addresses are listed",
            "pods_list_in_namespace with labelSelector matching the Service's selector to see "
            "if matching pods exist and are Ready",
            "pods_get each candidate pod to confirm readiness and the actual container port",
        ],
        "resolution_hints": [
            "No matching pods -> fix the Service selector or the pod labels so they align.",
            "Pods exist but not Ready -> the readiness/probe issue is the real root cause "
            "(see 'probe_failures').",
            "Port mismatch -> fix targetPort on the Service or containerPort on the pod spec.",
        ],
    },
    "deployment_rollout_stuck": {
        "summary": "Deployment rollout is stalled — new ReplicaSet not progressing, "
        "ProgressDeadlineExceeded, or old/new pods stuck side by side.",
        "likely_causes": [
            "New pod template fails to become Ready (crash loop, image pull error, failing probe)",
            "Resource requests for new pods can't be scheduled (see 'pending_pod')",
            "maxUnavailable/maxSurge configuration prevents progress under "
            "current cluster capacity",
        ],
        "diagnostic_steps": [
            "resources_get the Deployment and check status.conditions for "
            "type=Progressing reason=ProgressDeadlineExceeded, plus "
            "readyReplicas/updatedReplicas/availableReplicas counts",
            "resources_list ReplicaSets (apiVersion apps/v1, kind ReplicaSet) filtered by the "
            "Deployment's labelSelector to find the new ReplicaSet and its pod failures",
            "pods_list_in_namespace with the new ReplicaSet's pod-template-hash label to find "
            "the actual failing pods, then apply the relevant pod-level playbook to them",
            "events_list for the Deployment/ReplicaSet for rollout-related warnings",
        ],
        "resolution_hints": [
            "Root-cause the failing new pods first (crash/image/probe/scheduling) — the "
            "rollout itself is rarely the root cause, just the symptom.",
        ],
    },
    "pvc_pending": {
        "summary": "PersistentVolumeClaim stuck in Pending — pod cannot "
        "start because its volume isn't bound.",
        "likely_causes": [
            "No StorageClass (or the referenced one doesn't exist) and no matching static PV",
            "Dynamic provisioner failing (quota, permissions, backend storage issue)",
            "Requested access mode or size not satisfiable by any available PV",
        ],
        "diagnostic_steps": [
            "resources_get the PersistentVolumeClaim to check status.phase and any events "
            "surfaced in its status/conditions",
            "events_list for the PVC — provisioning failures are usually reported here with "
            "the provisioner's exact error",
            "resources_list StorageClasses (apiVersion storage.k8s.io/v1, kind StorageClass) "
            "to confirm the referenced class exists and which provisioner backs it",
        ],
        "resolution_hints": [
            "Missing/misnamed StorageClass -> fix storageClassName on the PVC.",
            "Provisioner error -> likely an infrastructure-level issue "
            "outside the cluster's control plane.",
        ],
    },
    "node_not_ready": {
        "summary": "A node is NotReady or under pressure, affecting all pods scheduled to it.",
        "likely_causes": [
            "Kubelet on the node is down or unable to reach the API server",
            "Node under DiskPressure/MemoryPressure/PIDPressure",
            "Network partition between the node and control plane",
        ],
        "diagnostic_steps": [
            "resources_get the Node (apiVersion v1, kind Node) and check status.conditions "
            "for Ready/DiskPressure/MemoryPressure/PIDPressure and their messages",
            "nodes_stats_summary or nodes_top for the node's actual resource utilization",
            "nodes_log with query='kubelet' to inspect kubelet's own logs for the reason",
            "pods_list_in_namespace across the cluster filtered by spec.nodeName to see which "
            "workloads are impacted",
        ],
        "resolution_hints": [
            "Resource pressure -> free up disk/memory on the node or reschedule workloads off it.",
            "Kubelet/network issue -> typically requires node-level (infra) intervention, "
            "outside what the cluster API can fix directly.",
        ],
    },
}


def list_debugging_skills() -> dict:
    """List the available Kubernetes debugging playbooks.

    Call this first when you suspect a known failure pattern (e.g. a pod
    stuck in CrashLoopBackOff, ImagePullBackOff, Pending, etc.) but are not
    sure which playbook applies, or to discover what playbooks exist.

    Returns:
        Dictionary mapping playbook topic keys to a one-line summary.
    """
    return {topic: data["summary"] for topic, data in PLAYBOOKS.items()}


def get_debugging_skill(topic: str) -> dict:
    """Retrieve a detailed Kubernetes debugging playbook for a known failure pattern.

    Args:
        topic: One of the topic keys returned by list_debugging_skills
            (e.g. "crashloopbackoff", "image_pull_error", "pending_pod",
            "oom_killed", "probe_failures", "service_no_endpoints",
            "deployment_rollout_stuck", "pvc_pending", "node_not_ready").

    Returns:
        Dictionary with "summary", "likely_causes", "diagnostic_steps", and
        "resolution_hints" for the requested topic, or an "error" key with
        the list of valid topics if the topic is not recognized.
    """
    normalized = topic.strip().lower().replace(" ", "_").replace("-", "_")
    playbook = PLAYBOOKS.get(normalized)
    if playbook is None:
        return {
            "error": f"Unknown topic '{topic}'.",
            "available_topics": list(PLAYBOOKS.keys()),
        }
    return playbook


TOOLS = [list_debugging_skills, get_debugging_skill]
