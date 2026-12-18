# Website

The page at <https://kubeinspector.naveenops.com>. Vue 3, Tailwind CSS and Vite, the same setup as llmcap and llmseal. The build prerenders the page, so it can be read without JavaScript.

```sh
npm install
npm run dev
npm run build    # writes dist/
```

## Version

`VERSION` in `src/data.js`. release-please raises it with each release (`extra-files` in `release-please-config.json`), so nothing has to be edited by hand.

## Deploy on Vercel

1. Import the repository and set **Root Directory** to `site`. `vercel.json` has the rest.
2. The domain is `kubeinspector.naveenops.com`.

## Editing

- Demo cases, test results and links: `src/data.js`. The cases are recorded from `evals/results/deepseek-flash.json`.
- Install commands: `src/install.js`.
- Settings: `src/options.json`. Update it together with `kubeinspector/config.py`.
- Everything else: `src/App.vue`.
- `vercel.json` sets a strict Content-Security-Policy. Inline scripts, `style` attributes and external files are blocked.
