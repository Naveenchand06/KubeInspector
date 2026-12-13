"""Static checks for the web UI's XSS and CSP rules.

The UI has no build step, so these guard the invariants a reviewer cares about:
no inline scripts/handlers (CSP), no CDNs or hotlinks, and a single sanitized
innerHTML sink.
"""

from __future__ import annotations

import re
from importlib import resources

STATIC = resources.files("kubeinspector").joinpath("static")
HTML = STATIC.joinpath("index.html").read_text(encoding="utf-8")
JS = STATIC.joinpath("app.js").read_text(encoding="utf-8")


def test_no_inline_scripts_or_handlers() -> None:
    for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", HTML, re.S):
        assert "src=" in m.group(1) and not m.group(2).strip()
    assert not re.search(r"\son[a-z]+\s*=", HTML, re.I)
    assert "<style" not in HTML and 'style="' not in HTML


def test_no_third_party_hosts() -> None:
    for text in (HTML, JS):
        assert not re.search(r"https?://(?!www\.w3\.org)", text), "no CDN / hotlinked assets"


def test_single_sanitized_innerhtml_sink() -> None:
    sinks = [m.start() for m in re.finditer(r"\.innerHTML\s*=", JS)]
    assert len(sinks) == 1
    window = JS[sinks[0] - 50 : sinks[0] + 120]
    assert "DOMPurify.sanitize" in window
    assert "insertAdjacentHTML" not in JS and "document.write" not in JS
    assert "eval(" not in JS and "new Function" not in JS


def test_vendored_libraries_present() -> None:
    vendor = STATIC.joinpath("vendor")
    assert vendor.joinpath("purify.min.js").is_file()
    assert vendor.joinpath("marked.umd.js").is_file()
