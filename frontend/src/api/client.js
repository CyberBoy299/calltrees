/**
 * The only module that talks to the backend.
 *
 * Everything else in the app calls these functions, so if the API moves or
 * grows an auth scheme, this is the single file that changes.
 *
 * ---------------------------------------------------------------------------
 * Where the API is, is decided at RUN time
 * ---------------------------------------------------------------------------
 * The UI and the service deploy as two separate things, and the same image has
 * to work in every namespace it is rolled into -- so the backend's address
 * cannot be baked into the bundle at build time. `public/config.js` sets
 * `window.__CALLTREES__` before the app loads, and the container writes that
 * file from `CALLTREES_API_BASE` when it starts. One image, any backend.
 *
 * Empty is the useful default, and it means "same origin": with nothing set
 * the app calls `/api` on whatever host served it, which is what the dev
 * server proxies and what an ingress or the bundled nginx routes. Point it at
 * the backend's own URL (`https://calltrees-api.apps.example.com/api`) and the
 * browser talks to it directly -- which needs that origin in the backend's
 * CALLTREES_CORS_ORIGINS, since it is then a cross-origin request.
 *
 * The build-time VITE_* variables still win where somebody set them, because
 * a developer pointing one tab at another backend should not have to touch a
 * file the container overwrites.
 */

/** Runtime settings, if the page carried any. Never throws: a page served
 *  without config.js is the ordinary same-origin case. */
function runtime() {
  try {
    return (typeof window !== 'undefined' && window.__CALLTREES__) || {}
  } catch {
    return {}
  }
}

/* Empty means SAME ORIGIN, and that is `/api` on this host -- not "" as a
 * base, which would send every call to the page's own root and get index.html
 * back. `??` alone will not do it: an unset env var is undefined, but an unset
 * *runtime* setting is the empty string config.js always defines, and `??`
 * does not fall back on empty. */
const CONFIGURED = import.meta.env.VITE_API_BASE || runtime().apiBase || ''
const BASE = CONFIGURED ? CONFIGURED.replace(/\/+$/, '') : '/api'
const API_KEY = import.meta.env.VITE_API_KEY || runtime().apiKey || ''

function headers(extra = {}) {
  return API_KEY ? { ...extra, 'X-API-Key': API_KEY } : extra
}

/** Throws an Error carrying the backend's `detail` message, which is written for humans. */
async function failure(response) {
  let detail = `${response.status} ${response.statusText}`
  try {
    const body = await response.json()
    if (body?.detail) {
      detail =
        typeof body.detail === 'string'
          ? body.detail
          : // pydantic validation errors arrive as a list
            body.detail.map((e) => `${e.loc?.join('.')}: ${e.msg}`).join('; ')
    }
  } catch {
    /* not JSON; keep the status line */
  }
  return new Error(detail)
}

async function getJSON(path) {
  const response = await fetch(`${BASE}${path}`, { headers: headers() })
  if (!response.ok) throw await failure(response)
  return response.json()
}

/**
 * What this deployment is and can do. `features` says which optional things
 * are actually wired up, so the UI can hide a control rather than offer one
 * that would quietly do nothing.
 */
export function getHealth() {
  return getJSON('/health')
}

/** The CDR providers this deployment is configured to query. */
export function listProviders() {
  return getJSON('/providers')
}

/** Start a build. Returns { id, status }. */
export async function createBuild(payload) {
  const response = await fetch(`${BASE}/builds`, {
    method: 'POST',
    headers: headers({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  })
  if (!response.ok) throw await failure(response)
  return response.json()
}

/** Current state of a job: status, progress lines, metrics, summary. */
export function getBuild(id) {
  return getJSON(`/builds/${id}`)
}

/**
 * A rendered result, as text.
 *
 * Fetched rather than linked because the API key travels in a header, which a
 * plain <iframe src> could not send.
 *
 * `lang` reaches the HTML renderer, which writes the page's own labels and its
 * <html lang/dir>. The other formats ignore it -- they carry data, not prose.
 *
 * `live` asks for the forest as it stands rather than waiting for the build to
 * finish. The server answers with the last layer it published, marked
 * `partial: true`; a finished job ignores the flag and gives its real result.
 */
export async function fetchResult(id, format, lang = 'en', live = false) {
  const query = new URLSearchParams({ format, lang })
  if (live) query.set('live', 'true')
  const response = await fetch(`${BASE}/builds/${id}/result?${query}`, {
    headers: headers(),
  })
  if (!response.ok) throw await failure(response)
  return response.text()
}

/**
 * What was said on one call, fetched now.
 *
 * The on-demand half of the speech feature: a build transcribes up to a cap,
 * and a reader who opens a call the sweep did not cover gets it from here. The
 * viewer asks for this through the frame; see ResultView.
 */
export function fetchTranscript(id, callId) {
  return getJSON(`/builds/${id}/transcript/${encodeURIComponent(callId)}`)
}

export async function forgetBuild(id) {
  await fetch(`${BASE}/builds/${id}`, { method: 'DELETE', headers: headers() })
}
