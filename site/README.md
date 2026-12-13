# kubeinspector.naveenops.com

Static project site: what KubeInspector is, an install configurator, and every config option.
It uses the same design system as learn.naveenops.com: `tokens.css` is copied verbatim from
`naveenops-notes/src/styles/tokens.css`, and the primitives in `styles.css` from its `global.css`.

* Plain HTML + CSS + one small JS file. No framework, no build step, no CDN, no tracking.
* Strict CSP (see `vercel.json`): no inline scripts or styles; the configurator builds its DOM with `textContent`.
* Fonts are self-hosted (SIL OFL, see `fonts/LICENSE.md`).

## Preview locally
```bash
python3 -m http.server -d site 8000   # http://localhost:8000
```

## Deploy (Vercel)
New project → import the repo → **Root Directory: `site`**, Framework preset: *Other*, no build command.
Add the domain `kubeinspector.naveenops.com` (CNAME `cname.vercel-dns.com`).

## Keep in sync
When config options, eval results or install steps change, update `index.html` (the options table and the eval table)
and `app.js` (the configurator).
