# ADR-0008: Vendored, integrity-checked frontend; no framework, no build step

Status: Accepted

## Decision
Keep the single-page vanilla-JS UI. `marked` and `DOMPurify` are vendored into `kubeinspector/static/vendor/` by `scripts/vendor-frontend.sh`, which pins versions and verifies sha512 integrity. There are no CDNs and no inline scripts/styles, so a strict CSP (`script-src 'self'`) is possible. The only `innerHTML` sink is the DOMPurify-sanitised Markdown; everything else uses `textContent`.

## Consequences
Upgrading a JS lib means rerunning the script and committing the files. Dependabot doesn't cover vendored files, which is a known gap.
