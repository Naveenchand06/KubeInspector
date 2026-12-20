# GitOps install (Argo CD)

1. Create the secrets out-of-band (never commit them):
   ```bash
   kubectl -n kubeinspector create secret generic kubeinspector-llm --from-literal=GOOGLE_API_KEY=...
   kubectl -n kubeinspector create secret generic kubeinspector-api-token --from-literal=API_AUTH_TOKEN="$(openssl rand -hex 32)"
   ```
   In a real GitOps setup, use SOPS, Sealed Secrets or External Secrets Operator instead.
2. Verify the image signature before you pin its digest:
   <!-- x-release-please-start-version -->
   ```bash
   cosign verify ghcr.io/naveenchand06/kubeinspector:2.1.0 \
     --certificate-identity-regexp 'https://github.com/Naveenchand06/KubeInspector/.github/workflows/release.yml@.*' \
     --certificate-oidc-issuer https://token.actions.githubusercontent.com
   ```
   <!-- x-release-please-end -->
3. `kubectl apply -f kubeinspector-application.yaml`

The Application deploys the **read-only** profile. To enable writes, use `values-write.yaml`
deliberately and through a reviewed PR.
