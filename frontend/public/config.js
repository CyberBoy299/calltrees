/* Runtime settings for the UI, read by src/api/client.js before the app runs.
 *
 * This copy is the DEVELOPMENT one and is deliberately empty: an empty apiBase
 * means "same origin", so `npm run dev` goes through Vite's proxy and a UI
 * served by nginx beside the backend goes through nginx. The container image
 * overwrites this file at start-up from CALLTREES_API_BASE, which is how one
 * image reaches whichever backend the namespace has.
 *
 * It is plain JS rather than JSON so it can be a <script> the page loads
 * before the bundle, with no fetch to wait for and nothing to fail.
 */
window.__CALLTREES__ = {
  // e.g. "https://calltrees-api.apps.example.com/api"
  apiBase: '',
  // Only for a deployment that guards the API with CALLTREES_API_KEY. Anything
  // here reaches the browser, so it is a shared key for a closed network, not
  // a secret.
  apiKey: '',
}
