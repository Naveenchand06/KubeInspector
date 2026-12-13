"""kind/kubectl helpers for the eval harness: create the cluster, apply
scenarios, wait until each reaches its failure state, tear down."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from evals.scenario import Scenario, WaitFor

_TRANSIENT = re.compile(r"timeout|handshake|connection refused|EOF|ServiceUnavailable", re.I)


class ClusterError(RuntimeError):
    pass


def _bin(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise ClusterError(f"'{name}' not found on PATH (needed for evals)")
    return path


class KindCluster:
    def __init__(self, name: str, kubeconfig: Path) -> None:
        self.name = name
        self.kubeconfig = kubeconfig

    # ------------------------------------------------------------ lifecycle --
    def exists(self) -> bool:
        out = subprocess.run(
            [_bin("kind"), "get", "clusters"], capture_output=True, text=True, check=True
        )
        return self.name in out.stdout.split()

    def create(self) -> None:
        if self.exists():
            subprocess.run(
                [
                    _bin("kind"),
                    "export",
                    "kubeconfig",
                    "--name",
                    self.name,
                    "--kubeconfig",
                    str(self.kubeconfig),
                ],
                check=True,
                capture_output=True,
            )
            return
        subprocess.run(
            [
                _bin("kind"),
                "create",
                "cluster",
                "--name",
                self.name,
                "--kubeconfig",
                str(self.kubeconfig),
                "--wait",
                "180s",
            ],
            check=True,
        )

    def delete(self) -> None:
        subprocess.run([_bin("kind"), "delete", "cluster", "--name", self.name], check=False)

    # -------------------------------------------------------------- kubectl --
    def kubectl(
        self, *args: str, stdin: str | None = None, check: bool = True, attempts: int = 4
    ) -> str:
        """Run kubectl; retry transient API-server errors (kind on a busy laptop drops some)."""
        for attempt in range(attempts):
            res = subprocess.run(
                [_bin("kubectl"), "--kubeconfig", str(self.kubeconfig), *args],
                input=stdin,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 or not _TRANSIENT.search(res.stderr):
                break
            time.sleep(5 * (attempt + 1))
        if check and res.returncode != 0:
            raise ClusterError(f"kubectl {' '.join(args)} failed: {res.stderr.strip()}")
        return res.stdout

    def apply_scenario(self, sc: Scenario) -> None:
        self.kubectl("create", "namespace", sc.namespace, check=False)
        # --validate=false: skips the OpenAPI download, which is what times out under load.
        self.kubectl("apply", "--validate=false", "-n", sc.namespace, "-f", str(sc.manifest))

    def delete_scenario(self, sc: Scenario) -> None:
        self.kubectl("delete", "namespace", sc.namespace, "--wait=false", check=False)

    def pods(self, namespace: str, selector: str) -> list[dict[str, Any]]:
        out = self.kubectl("get", "pods", "-n", namespace, "-l", selector, "-o", "json")
        return json.loads(out).get("items", [])

    # ---------------------------------------------------------------- waits --
    def wait_for(self, sc: Scenario) -> float:
        """Block until the scenario's failure state is reached; return seconds waited."""
        w = sc.wait_for
        start = time.monotonic()
        while time.monotonic() - start < w.timeout_seconds:
            pods = self.pods(sc.namespace, w.selector)
            if pods and any(_matches(p, w) for p in pods):
                time.sleep(w.settle_seconds)
                return time.monotonic() - start
            time.sleep(3)
        raise ClusterError(
            f"{sc.id}: timed out waiting for failure state {w.model_dump(exclude_defaults=True)}"
        )


def _matches(pod: dict[str, Any], w: WaitFor) -> bool:
    status = pod.get("status", {})
    containers = status.get("containerStatuses") or []
    inits = status.get("initContainerStatuses") or []
    if w.phase and status.get("phase") != w.phase:
        return False
    if w.waiting_reason:
        reasons = {
            (c.get("state", {}).get("waiting") or {}).get("reason") for c in [*containers, *inits]
        }
        if not reasons & set(w.waiting_reason):
            return False
    if w.last_terminated_reason:
        reasons = {
            (c.get("lastState", {}).get("terminated") or {}).get("reason") for c in containers
        } | {(c.get("state", {}).get("terminated") or {}).get("reason") for c in containers}
        if not reasons & set(w.last_terminated_reason):
            return False
    if w.running_not_ready and not (
        status.get("phase") == "Running"
        and containers
        and not all(c.get("ready") for c in containers)
    ):
        return False
    if w.ready and not (containers and all(c.get("ready") for c in containers)):
        return False
    if w.init_failed:
        failed = any(
            (
                (
                    c.get("lastState", {}).get("terminated")
                    or c.get("state", {}).get("terminated")
                    or {}
                ).get("exitCode", 0)
            )
            != 0
            for c in inits
        )
        if not failed:
            return False
    return True
