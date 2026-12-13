"""The redactor is the control that keeps credentials from reaching the LLM.

Samples are realistic but fake (generated, not real credentials).
"""

from __future__ import annotations

import json

import pytest
import yaml

from kubeinspector.security.redaction import looks_like_secret_value, redact_obj, redact_text
from tests.conftest import POD_YAML_WITH_SECRETS

# Fake credentials assembled at runtime so secret scanners (GitHub push
# protection, gitleaks) don't flag the test file itself.
_STRIPE_FAKE = "sk_" + "live_" + "0000FAKE0000FAKE0000FAKE"
_SLACK_FAKE = "xox" + "b-000000000000-fakefakefake"

FAKE_JWT = (
    "eyJhbGciOiJSUzI1NiIsImtpZCI6IjEyMyJ9."
    "eyJpc3MiOiJrdWJlcm5ldGVzL3NlcnZpY2VhY2NvdW50Iiwic3ViIjoic3lzdGVtOnNhOmRlZmF1bHQifQ."
    "c2lnbmF0dXJlc2lnbmF0dXJlc2lnbmF0dXJl"
)


class TestStructuredPass:
    def test_pod_env_values_are_masked(self) -> None:
        out = redact_text(POD_YAML_WITH_SECRETS)
        assert "Sup3rS3cret!" not in out.text
        assert "pgpass123" not in out.text
        assert "9fJk2LmQ8xZr4TbW7nVc1HsY6pDe3GaU" not in out.text  # high-entropy, innocuous name
        # Non-sensitive data survives so the model can still diagnose.
        assert "CrashLoopBackOff" in out.text
        assert "ghcr.io/acme/checkout:1.4.2" in out.text
        assert "value: info" in out.text
        # Secret *references* are kept: they are diagnostic, not sensitive.
        assert "secretKeyRef" in out.text and "stripe" in out.text
        assert out.counts["sensitive_env"] >= 2
        assert out.counts["last_applied_configuration"] == 1

    def test_header_comment_is_preserved(self) -> None:
        out = redact_text(POD_YAML_WITH_SECRETS)
        assert out.text.startswith("# The following resource (YAML format) was found:")
        # And the body is still valid YAML.
        body = out.text.split("\n", 1)[1]
        assert yaml.safe_load(body)["kind"] == "Pod"

    def test_secret_manifest_data_and_stringdata_are_blanked(self) -> None:
        secret = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": "db"},
            "data": {"password": "aHVudGVyMg==", "username": "YWRtaW4="},
            "stringData": {"token": "plain-text-token"},
        }
        out = redact_text(json.dumps(secret))
        assert "aHVudGVyMg==" not in out.text
        assert "YWRtaW4=" not in out.text
        assert "plain-text-token" not in out.text
        assert out.counts["secret_data"] == 3

    def test_secret_inside_a_list_is_blanked(self) -> None:
        listing = yaml.safe_dump(
            {"items": [{"kind": "Secret", "metadata": {"name": "x"}, "data": {"k": "dmFsdWU="}}]}
        )
        assert "dmFsdWU=" not in redact_text(listing).text

    def test_configmap_sensitive_keys_masked_others_kept(self) -> None:
        cm = yaml.safe_dump(
            {
                "kind": "ConfigMap",
                "data": {
                    "api_key": "abcd1234efgh",
                    "feature_flag": "true",
                    "db_password": "pw-1234",
                },
            }
        )
        out = redact_text(cm).text
        assert "abcd1234efgh" not in out and "pw-1234" not in out
        assert "feature_flag: 'true'" in out


class TestPatternPass:
    @pytest.mark.parametrize(
        ("raw", "secret"),
        [
            (f"Authorization: Bearer {FAKE_JWT}", FAKE_JWT),
            (f"token={FAKE_JWT}", FAKE_JWT),
            ("aws_access_key_id=AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7EXAMPLE"),
            (
                "using key ghp_1234567890abcdefghijklmnopqrstuvwxyzAB",
                "ghp_1234567890abcdefghijklmnopqrstuvwxyzAB",
            ),
            (
                "GOOGLE_API_KEY AIzaSyA1234567890abcdefghijklmnopqrstuv",
                "AIzaSyA1234567890abcdefghijklmnopqrstuv",
            ),
            (
                "anthropic sk-ant-api03-abcdefghijklmnopqrstuvwxyz012345",
                "sk-ant-api03-abcdefghijklmnopqrstuvwxyz012345",
            ),
            ("connecting to mongodb://admin:Pa55w0rd@mongo:27017/app", "Pa55w0rd"),
            ("redis://:r3d1sP4ss@cache:6379/0", "r3d1sP4ss"),
            ('{"password": "hunter2-hunter2"}', "hunter2-hunter2"),
            ("db.password = correcthorsebattery", "correcthorsebattery"),
            ("slack " + _SLACK_FAKE, _SLACK_FAKE),
            ("stripe " + _STRIPE_FAKE, _STRIPE_FAKE),
        ],
    )
    def test_credentials_in_free_text(self, raw: str, secret: str) -> None:
        out = redact_text(raw)
        assert secret not in out.text, out.text
        assert "[REDACTED:" in out.text

    def test_private_key_block(self) -> None:
        pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA0Z3VS5JJcds3xfn\n-----END RSA PRIVATE KEY-----"
        out = redact_text(f"loaded key:\n{pem}\ndone")
        assert "MIIEpAIBAAKCAQEA0Z3VS5JJcds3xfn" not in out.text
        assert out.text.endswith("done")

    def test_url_keeps_user_and_host(self) -> None:
        out = redact_text("dial postgres://app:s3cr3t@db.internal:5432/app failed").text
        assert "postgres://app:[REDACTED:url_credentials]@db.internal:5432/app" in out

    def test_benign_log_lines_untouched(self) -> None:
        line = "2026-12-01T10:00:00Z INFO GET /healthz 200 12ms image=nginx:1.27 sha256:abc123"
        assert redact_text(line).text == line

    def test_idempotent(self) -> None:
        once = redact_text(POD_YAML_WITH_SECRETS).text
        assert redact_text(once).text == once


class TestHelpers:
    def test_high_entropy_heuristic(self) -> None:
        assert looks_like_secret_value("9fJk2LmQ8xZr4TbW7nVc1HsY6pDe3GaU")
        assert not looks_like_secret_value("info")
        assert not looks_like_secret_value("/var/lib/data/some/long/path/here")
        assert not looks_like_secret_value("sha256:" + "a" * 64)
        assert not looks_like_secret_value("this is a long sentence with spaces in it")

    def test_redact_obj_recurses(self) -> None:
        obj = {"a": ["password=topsecret1"], "b": {"c": FAKE_JWT}, "n": 3}
        out, counts = redact_obj(obj)
        assert "topsecret1" not in json.dumps(out)
        assert FAKE_JWT not in json.dumps(out)
        assert out["n"] == 3
        assert sum(counts.values()) == 2

    def test_empty(self) -> None:
        assert redact_text("").text == ""
