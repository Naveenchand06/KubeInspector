# Security policy

## Reporting a vulnerability
Please **don't open a public issue**. Report privately via
[GitHub Security Advisories](https://github.com/Naveenchand06/KubeInspector/security/advisories/new).
Expect an acknowledgement within 3 working days. Please include the version, configuration
(`kubeinspector config` output; it contains no secrets), and reproduction steps.

## Scope
In scope, and we especially want these:
* Any way to make the agent **write, exec or delete** in the default read-only configuration.
* Any way to get **Secret data, kubeconfig contents or provider API keys** into LLM requests, logs, metrics, traces or the UI.
* Prompt-injection techniques that defeat the untrusted-data envelope **and cause an action** (wrong text alone is a known limitation).
* XSS / CSP bypasses in the web UI; auth or rate-limit bypasses.
* Supply-chain issues in the image, chart or release pipeline.

Out of scope: findings that need `TOOL_POLICY=read-write` *and* a human approving the action;
misdiagnoses; DoS against an instance deployed without auth or rate limits.

## Supported versions
Only the latest 2.x release gets security fixes.

## Verifying releases
```bash
cosign verify ghcr.io/naveenchand06/kubeinspector:<version> \
  --certificate-identity-regexp 'https://github.com/Naveenchand06/KubeInspector/.github/workflows/release.yml@.*' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```
The SPDX SBOM is attached to each GitHub release and as a cosign attestation.

## Design
Threat model and controls: [docs/design-v2.md](docs/design-v2.md), ADRs 0001, 0002 and 0004.
