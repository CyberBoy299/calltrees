# calltrees frontend

React + Vite single-page app for the calltrees service. Static files only — it
talks to the backend over `/api` and holds no state of its own.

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
  useBuild.js           POST once, then poll until the job settles
  api/client.js         the only module that talks to the backend
  components/
    ProviderPicker.jsx  which configured CDR provider, + field-mapping overrides
    ParamsForm.jsx      the analysis parameters (names match the library's)
    BuildStatus.jsx     status, progress lines, metric tiles
    ResultView.jsx      format switcher, download, and the interactive viewer
```

Two decisions worth knowing:

**The visualization is not reimplemented here.** The backend already renders a
self-contained interactive page — collapsible tree, timeline, sortable table —
from the library's own viewer, which the CLI also uses.
`ResultView` fetches that HTML and puts it in a sandboxed `<iframe srcDoc>`, so
there is one renderer, not two that can drift.

**Results are fetched, not linked.** The API key travels in a header, which a
plain `<iframe src>` could not send, so the result is fetched as text first.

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
