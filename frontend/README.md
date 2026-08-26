# calltrees frontend

React + Vite single-page app for the calltrees service. Static files only — it
talks to the backend over HTTP and holds no state of its own.

It is **one of the repository's two deployables**: `docker build ./frontend`
produces an nginx image that serves the built bundle, and `backend/` is a
separate image and a separate Deployment. The two meet only over HTTP; see
[`deploy/openshift`](../deploy/openshift).

**Where the API is, is a run-time setting.** `public/config.js` defines
`window.__CALLTREES__` before the bundle loads, and the container rewrites that
file from `CALLTREES_API_BASE` when it starts — so one image works against any
backend. Empty means same origin (`/api` on whatever host served the page),
which is what `npm run dev` and the nginx `/api` proxy both provide. Point it
at the backend's own URL and the browser talks to it directly, which needs that
origin in the backend's `CALLTREES_CORS_ORIGINS`.

## Run it

```bash
npm install
npm run dev          # http://localhost:5173, proxies /api to :8000
```

Point it at a backend on another port:

```bash
BACKEND_URL=http://localhost:8077 npm run dev
```

Production build (static assets into `dist/`):

```bash
npm run build
```

## How it fits together

```
App.jsx                 state lives here and flows down; no store, no router
  i18n.jsx              the strings, and the direction that comes with them
  useBuild.js           POST once, then poll until the job settles
  api/client.js         the only module that talks to the backend
  components/
    LanguageToggle.jsx  English / עברית
    ProviderPicker.jsx  which configured CDR provider, + field-mapping overrides
    ParamsForm.jsx      the analysis parameters (names match the library's)
    BuildStatus.jsx     status, progress lines, metric tiles
    ResultView.jsx      the interactive viewer, and downloading it
```

Three decisions worth knowing:

**The visualization is not reimplemented here.** The backend already renders a
self-contained interactive page — graph, collapsible tree, timeline, sortable
table — from the library's own viewer, which the CLI also uses.
`ResultView` fetches that HTML and puts it in a sandboxed `<iframe srcDoc>`, so
there is one renderer, not two that can drift.

**That page is the only view here.** The other formats (`tree`, `unicode`,
`json`, `csv`, `dot`) are still served by `?format=` for scripts and pipelines,
but showing them as panes of text was a worse way to read a forest than the page
that has all six views in it. The frame is tall on purpose: the viewer scrolls
inside itself and its own toolbar sticks to the top of that scroll.

**Results are fetched, not linked.** The API key travels in a header, which a
plain `<iframe src>` could not send, so the result is fetched as text first.

**Language is one setting, and direction comes with it.** `i18n.jsx` holds one
flat dictionary per language plus its direction; picking Hebrew sets
`<html lang dir>` and the stylesheet — written in logical properties, not
`left`/`right` — mirrors the interface. The choice is remembered in
localStorage, and it travels to the backend as `?lang=` so the result page
comes back in the same language: switching language re-fetches it rather than
restyling it here, which keeps the single-renderer rule intact. Phone numbers,
timestamps and provider field keys stay LTR inside an RTL page.

## Configuration

Vite environment variables, set at build time (or in `.env.local`):

| Variable | Default | Meaning |
|---|---|---|
| `VITE_API_BASE` | `/api` | Where the API lives |
| `VITE_API_KEY` | unset | Sent as `X-API-Key` when the backend requires one |
| `BACKEND_URL` | `http://localhost:8000` | Dev-server proxy target (not baked into the build) |

`VITE_*` values are compiled into the bundle and visible to anyone with the
page. On a closed network that is usually fine; if it is not, terminate auth at
your ingress instead.
