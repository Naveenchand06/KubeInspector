"""Secret redaction for everything that leaves the process towards an LLM.

Threat: tool output (pod specs, logs, events, ConfigMaps) routinely contains
credentials — env values, connection strings, tokens printed in logs, the
``last-applied-configuration`` annotation that embeds a full manifest. Sending
those to a third-party LLM provider is data exfiltration, whatever that
provider's retention policy is (see ADR-0004).

Strategy, in order:

1. **Structural pass.** If the text is YAML/JSON (MCP tools return YAML), walk
   it: blank ``data``/``stringData`` of anything with ``kind: Secret``, blank
   env values whose *name* looks sensitive, mask scalar values under
   sensitive keys, and drop ``last-applied-configuration`` wholesale.
2. **Pattern pass.** Regexes for well-known credential formats (JWTs, cloud
   keys, PEM private keys, bearer tokens, URL userinfo, ``password=...``) run
   over the result, so free-text logs are covered too.

Redaction is lossy by design and errs toward over-masking: a masked
non-secret costs a little diagnostic signal, a leaked secret is an incident.
Masks keep the *shape* (``[REDACTED:jwt]``) so the model can still reason
("the app got a JWT", "DB_PASSWORD is set").
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import yaml

MASK = "[REDACTED:{}]"

# Key names that indicate the associated *value* is sensitive.
_SENSITIVE_KEY = re.compile(
    r"(?i)(pass(word|wd|phrase)?|pwd|secret|token|api[-_]?key|apikey|access[-_]?key|private[-_]?key|"
    r"client[-_]?secret|credential|auth(orization)?|bearer|session[-_]?(key|id)|cookie|"
    r"signing[-_]?key|encryption[-_]?key|master[-_]?key|salt|"
    r"conn(ection)?[-_]?str(ing)?|dsn|database[-_]?url|db[-_]?url|jdbc[-_]?url|"
    r"(mongo|redis|amqp|postgres(ql)?|mysql)[-_]?(uri|url))"
)
# Keys that *contain* a sensitive word but are references or metadata, not values.
_SAFE_KEY = re.compile(
    r"(?i)^(secretKeyRef|secretRef|secretName|tokenSecretRef|imagePullSecrets|"
    r"automountServiceAccountToken|serviceAccountToken|expirationSeconds|audience|"
    r"auth_mode|authMode|passwordRef|tokenRequests)$"
)

_LAST_APPLIED = "kubectl.kubernetes.io/last-applied-configuration"
_STRUCTURED_MAX_CHARS = 500_000  # don't YAML-parse arbitrarily large blobs


@dataclass(frozen=True)
class _Pattern:
    name: str
    regex: re.Pattern[str]
    # Group to replace; 0 = whole match.
    group: int = 0


_PATTERNS: tuple[_Pattern, ...] = (
    _Pattern(
        "private_key",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
            re.S,
        ),
    ),
    _Pattern("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    _Pattern("aws_access_key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    _Pattern(
        "github_token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})")
    ),
    _Pattern("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    _Pattern("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    _Pattern("llm_api_key", re.compile(r"\bsk-(ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    _Pattern("stripe_key", re.compile(r"\b[rs]k_(live|test)_[A-Za-z0-9]{16,}")),
    # scheme://user:password@host  -> keep scheme/user/host, mask password
    _Pattern("url_credentials", re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s:/@]*:([^\s@/]+)@"), 1),
    _Pattern("bearer_token", re.compile(r"(?i)\b(bearer|basic)\s+([A-Za-z0-9._~+/=-]{16,})"), 2),
    # key=value / key: value / "key": "value" with a sensitive key, in free text.
    _Pattern(
        "credential_kv",
        re.compile(
            r"""(?ix)
            (?:^|[\s,;{("'])
            [\w.-]*(?:pass(?:word|wd)?|pwd|secret|token|api[-_]?key|access[-_]?key|
               client[-_]?secret|private[-_]?key)[\w.-]*
            ["']?[ \t]*[:=][ \t]*["']?
            ([^\s"',;}&)]{4,})
            """
        ),
        1,
    ),
)


@dataclass
class RedactionResult:
    text: str
    counts: Counter[str] = field(default_factory=Counter)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def _is_sensitive_key(key: str) -> bool:
    return bool(_SENSITIVE_KEY.search(key)) and not _SAFE_KEY.match(key)


def _shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    freq = Counter(s)
    return -sum((c / len(s)) * math.log2(c / len(s)) for c in freq.values())


def looks_like_secret_value(value: str) -> bool:
    """Heuristic for env values with an innocuous name (e.g. ``FOO=AbX9...``).

    High-entropy, long, no spaces, not a path/URL/digest/number.
    """
    v = value.strip()
    if len(v) < 24 or " " in v or v.startswith(("/", "sha256:", "http://", "https://")):
        return False
    if re.fullmatch(r"[0-9.:-]+", v):
        return False
    return _shannon_entropy(v) >= 4.0


class _Walker:
    def __init__(self) -> None:
        self.counts: Counter[str] = Counter()

    def _mask(self, kind: str) -> str:
        self.counts[kind] += 1
        return MASK.format(kind)

    def walk(self, node: Any) -> Any:
        if isinstance(node, dict):
            return self._walk_dict(node)
        if isinstance(node, list):
            return [self.walk(x) for x in node]
        return node

    def _walk_dict(self, node: dict[Any, Any]) -> dict[Any, Any]:
        kind = str(node.get("kind", "")).lower()
        out: dict[Any, Any] = {}
        # Env var entry: {"name": "DB_PASSWORD", "value": "..."}
        env_name = (
            node.get("name") if "value" in node and isinstance(node.get("name"), str) else None
        )
        for k, v in node.items():
            key = str(k)
            if kind == "secret" and key in ("data", "stringData") and isinstance(v, dict):
                out[k] = {sk: self._mask("secret_data") for sk in v}
            elif key == _LAST_APPLIED:
                out[k] = self._mask("last_applied_configuration")
            elif key == "value" and env_name is not None and isinstance(v, str) and v:
                if _is_sensitive_key(env_name):
                    out[k] = self._mask("sensitive_env")
                elif looks_like_secret_value(v):
                    out[k] = self._mask("high_entropy_env")
                else:
                    out[k] = v
            elif (
                isinstance(v, str | int | float)
                and not isinstance(v, bool)
                and _is_sensitive_key(key)
            ):
                out[k] = self._mask("sensitive_field") if str(v) else v
            else:
                out[k] = self.walk(v)
        return out


def _split_comment_header(text: str) -> tuple[str, str]:
    """MCP tools prefix YAML with '# The following ... were found:' lines."""
    lines = text.split("\n")
    i = 0
    while i < len(lines) and lines[i].lstrip().startswith("#"):
        i += 1
    return "\n".join(lines[:i]), "\n".join(lines[i:])


def _structured_pass(text: str) -> tuple[str, Counter[str]]:
    if len(text) > _STRUCTURED_MAX_CHARS:
        return text, Counter()
    header, body = _split_comment_header(text)
    stripped = body.strip()
    if not stripped or not (stripped[0] in "{[-" or re.match(r"^[\w\"'.-]+\s*:", stripped)):
        return text, Counter()
    try:
        # safe_load: no arbitrary object construction. Input is serialized by
        # the MCP server, so attacker-controlled strings arrive quoted and
        # cannot introduce anchors/aliases.
        data = json.loads(stripped) if stripped[0] in "{[" else yaml.safe_load(stripped)
    except (ValueError, yaml.YAMLError):
        return text, Counter()
    if not isinstance(data, dict | list):
        return text, Counter()
    walker = _Walker()
    redacted = walker.walk(data)
    if not walker.counts:
        return text, Counter()
    dumped = yaml.safe_dump(redacted, sort_keys=False, allow_unicode=True, width=10_000)
    return (f"{header}\n{dumped}" if header else dumped), walker.counts


def _pattern_pass(text: str) -> tuple[str, Counter[str]]:
    counts: Counter[str] = Counter()
    for pat in _PATTERNS:

        def _sub(m: re.Match[str], pat: _Pattern = pat) -> str:
            value = m.group(pat.group)
            if value is None or value.startswith("[REDACTED"):
                return m.group(0)
            counts[pat.name] += 1
            if pat.group == 0:
                return MASK.format(pat.name)
            start, end = m.span(pat.group)
            base = m.start(0)
            whole = m.group(0)
            return whole[: start - base] + MASK.format(pat.name) + whole[end - base :]

        text = pat.regex.sub(_sub, text)
    return text, counts


def redact_text(text: str) -> RedactionResult:
    """Redact credentials from a single string (YAML, JSON, logs or prose)."""
    if not text:
        return RedactionResult(text)
    text, c1 = _structured_pass(text)
    text, c2 = _pattern_pass(text)
    return RedactionResult(text, c1 + c2)


def redact_obj(obj: Any) -> tuple[Any, Counter[str]]:
    """Recursively redact every string inside a JSON-like object."""
    counts: Counter[str] = Counter()

    def _r(node: Any) -> Any:
        if isinstance(node, str):
            res = redact_text(node)
            counts.update(res.counts)
            return res.text
        if isinstance(node, dict):
            return {k: _r(v) for k, v in node.items()}
        if isinstance(node, list | tuple):
            return [_r(v) for v in node]
        return node

    return _r(obj), counts
