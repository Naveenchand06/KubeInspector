"""HTTP layer: auth, rate limiting, size limits, headers, CORS, SSE framing."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kubeinspector.api.app import create_app
from kubeinspector.api.security import CONTENT_SECURITY_POLICY, RateLimiter
from kubeinspector.service import DailyBudgetExhaustedError, ServiceBusyError
from tests.conftest import make_settings


class FakeService:
    def __init__(self, admit_error: Exception | None = None) -> None:
        self.calls: list[tuple[str, str | None]] = []
        self.admit_error = admit_error
        self.closed = False

    def admit(self) -> None:
        if self.admit_error:
            raise self.admit_error

    async def investigate(
        self, prompt: str, *, namespace: str | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        self.calls.append((prompt, namespace))
        yield {"type": "metadata", "investigation_id": "abc"}
        yield {"type": "tool_start", "tool": "pods_list", "call_id": "1", "args": {}}
        yield {"type": "diagnosis", "diagnosis": {"summary": "<img src=x onerror=alert(1)>"}}
        yield {"type": "done"}

    async def close(self) -> None:
        self.closed = True


def client(svc: FakeService | None = None, **settings: Any) -> TestClient:
    return TestClient(create_app(make_settings(**settings), service=svc or FakeService()))


def sse_events(body: str) -> list[dict[str, Any]]:
    return [json.loads(line[6:]) for line in body.split("\n") if line.startswith("data: ")]


def test_investigate_streams_sse() -> None:
    svc = FakeService()
    with client(svc) as c:
        r = c.post("/api/investigate", json={"prompt": "why?", "namespace": "shop"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert [e["type"] for e in sse_events(r.text)] == [
        "metadata",
        "tool_start",
        "diagnosis",
        "done",
    ]
    assert svc.calls == [("why?", "shop")]


def test_security_headers_on_every_response() -> None:
    with client() as c:
        for path in ("/", "/healthz", "/api/config"):
            h = c.get(path).headers
            assert h["content-security-policy"] == CONTENT_SECURITY_POLICY
            assert h["x-content-type-options"] == "nosniff"
            assert h["x-frame-options"] == "DENY"
            assert h["referrer-policy"] == "no-referrer"
            assert len(h["x-request-id"]) == 32


def test_csp_has_no_unsafe_sources() -> None:
    assert "unsafe-inline" not in CONTENT_SECURITY_POLICY
    assert "unsafe-eval" not in CONTENT_SECURITY_POLICY
    assert "script-src 'self'" in CONTENT_SECURITY_POLICY


def test_request_id_echoed_only_if_safe() -> None:
    with client() as c:
        assert (
            c.get("/healthz", headers={"X-Request-ID": "abc123"}).headers["x-request-id"]
            == "abc123"
        )
        rid = c.get("/healthz", headers={"X-Request-ID": "bad\r\nvalue"}).headers["x-request-id"]
        assert rid != "bad\r\nvalue" and len(rid) == 32


@pytest.mark.parametrize(
    "payload",
    [
        {"prompt": ""},
        {"prompt": "x", "namespace": "Bad_NS"},
        {"prompt": "x", "unexpected": 1},
        {"prompt": "x" * 2001},
    ],
)
def test_input_validation(payload: dict[str, Any]) -> None:
    with client(max_request_bytes=100_000) as c:
        assert c.post("/api/investigate", json=payload).status_code == 422


def test_body_size_limit() -> None:
    with client(max_request_bytes=1024) as c:
        r = c.post(
            "/api/investigate",
            content=b'{"prompt":"' + b"a" * 5000 + b'"}',
            headers={"content-type": "application/json"},
        )
    assert r.status_code == 413


def test_auth_required_when_configured() -> None:
    with client(api_auth_token="s3cret-token") as c:
        assert c.post("/api/investigate", json={"prompt": "x"}).status_code == 401
        bad = {"Authorization": "Bearer nope"}
        assert c.post("/api/investigate", json={"prompt": "x"}, headers=bad).status_code == 401
        good = {"Authorization": "Bearer s3cret-token"}
        assert c.post("/api/investigate", json={"prompt": "x"}, headers=good).status_code == 200
        assert c.get("/metrics").status_code == 401
        assert c.get("/metrics", headers=good).status_code == 200
        # The UI shell and health checks stay public.
        assert c.get("/").status_code == 200 and c.get("/healthz").status_code == 200
        assert c.get("/api/config").json()["auth_required"] is True


def test_rate_limit() -> None:
    with client(rate_limit_per_minute=2) as c:
        codes = [c.post("/api/investigate", json={"prompt": "x"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_rate_limiter_refills() -> None:
    rl = RateLimiter(per_minute=60)
    for _ in range(60):
        assert rl.allow("a", now=0.0)[0]
    allowed, retry = rl.allow("a", now=0.0)
    assert not allowed and retry > 0
    assert rl.allow("a", now=1.5)[0]
    assert rl.allow("b", now=0.0)[0]  # per client


def test_rate_limiter_bounded_memory() -> None:
    rl = RateLimiter(per_minute=5, max_clients=10)
    for i in range(100):
        rl.allow(f"ip-{i}", now=0.0)
    assert len(rl._buckets) == 10


@pytest.mark.parametrize("exc", [ServiceBusyError("busy"), DailyBudgetExhaustedError("spent")])
def test_admission_errors_are_429(exc: Exception) -> None:
    with client(FakeService(admit_error=exc)) as c:
        assert c.post("/api/investigate", json={"prompt": "x"}).status_code == 429


def test_cors_locked_down_by_default() -> None:
    with client() as c:
        r = c.options(
            "/api/investigate",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        assert "access-control-allow-origin" not in r.headers


def test_cors_explicit_origin() -> None:
    with client(cors_allowed_origins="https://ui.example") as c:
        ok = c.options(
            "/api/investigate",
            headers={"Origin": "https://ui.example", "Access-Control-Request-Method": "POST"},
        )
        assert ok.headers["access-control-allow-origin"] == "https://ui.example"
        bad = c.options(
            "/api/investigate",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        assert bad.headers.get("access-control-allow-origin") != "https://evil.example"


def test_demo_mode_hides_docs_and_offers_presets() -> None:
    with client(demo_mode=True) as c:
        assert c.get("/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 404
        assert c.get("/api/config").json()["preset_prompts"]


def test_metrics_exposed() -> None:
    with client() as c:
        body = c.get("/metrics").text
    assert "kubeinspector_investigations_total" in body
    assert "kubeinspector_tool_calls_total" in body


def test_service_closed_on_shutdown() -> None:
    svc = FakeService()
    with client(svc):
        pass
    assert svc.closed


def test_static_assets_are_local() -> None:
    with client() as c:
        html = c.get("/").text
        assert c.get("/static/app.js").status_code == 200
        assert c.get("/static/vendor/purify.min.js").status_code == 200
    assert "https://" not in html.split("<body>")[0]  # no CDN in <head>
