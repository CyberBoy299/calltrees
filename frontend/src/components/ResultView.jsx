/**
 * The built forest.
 *
 * The rich view is NOT reimplemented here. The backend already renders a
 * self-contained interactive page -- graph, collapsible tree, timeline,
 * sortable table, speech -- from the library's own viewer, so this component
 * fetches that HTML and drops it into a sandboxed iframe. One renderer, shared
 * by the CLI, the offline sandbox and this app.
 *
 * The HTML page is the only view here. The other formats (tree, unicode, json,
 * csv, dot) are still served by `/result?format=` for scripts and pipelines --
 * they were just a worse way to read a forest than the page that has all five
 * views in it, so the UI no longer offers them.
 *
 * The language travels with the request rather than being applied here: the
 * page is rendered server-side and carries its own <html lang/dir>, so
 * switching language re-fetches it. That keeps one renderer, in every language.
 *
 * ---------------------------------------------------------------------------
 * Watching a build instead of waiting for one
 * ---------------------------------------------------------------------------
 * A build against a rate-limited provider is minutes of a progress log
 * followed by everything at once, which reads as a hang. The server publishes
 * its forest after every expansion step, so this shows the first layer as soon
 * as it exists and grows the picture from there.
 *
 * The important part is HOW it grows. The page is loaded ONCE, and every later
 * layer is pushed into it as data (`calltrees:data`). Re-setting `srcDoc`
 * would reload the frame and cost the reader -- every time a layer landed --
 * the tab they were on, the numbers they had dragged, the call they had
 * selected, the filter they had typed and where they had scrolled to. Which is
 * exactly when they are watching.
 *
 * The same channel carries the other direction: the viewer asks for a
 * transcript it does not have, this fetches it, and it goes back the same way.
 * That is the only way the page can reach the network at all -- it makes no
 * requests of its own, by design -- and it is what makes speech load on demand
 * inside the app while the downloaded file stays a file that works offline.
 */

import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchResult, fetchTranscript } from '../api/client.js'
import { useI18n } from '../i18n.jsx'
import { useTheme } from '../theme.jsx'

export default function ResultView({ job }) {
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const frame = useRef(null)
  // What the frame was last given, so a payload that has not moved is not
  // pushed again -- polling ticks far more often than layers land.
  const pushed = useRef(null)
  const { lang, t } = useI18n()
  const { theme } = useTheme()

  const done = job?.status === 'done'
  const calls = job?.metrics?.calls ?? 0
  // Something to show: a finished build with calls in it, or a running one
  // that has published at least one layer.
  const ready = job != null && ((done && calls > 0) || (job.partial_seq ?? 0) > 0)
  const jobId = ready ? job.id : null
  const seq = done ? 'done' : (job?.partial_seq ?? 0)

  const post = useCallback((message) => {
    const window_ = frame.current?.contentWindow
    if (window_) window_.postMessage(message, '*')
  }, [])

  // The frame is its own document, so the theme button cannot reach its
  // stylesheet; the theme travels with the hello and again on every change.
  const announce = useCallback(
    () => post({ type: 'calltrees:host', transcripts: true, theme }),
    [post, theme],
  )

  useEffect(() => {
    if (loaded) post({ type: 'calltrees:theme', theme })
  }, [loaded, theme, post])

  // The page is loaded once per job and language. Everything after that
  // arrives as data -- see the note above.
  useEffect(() => {
    setLoaded(false)
    pushed.current = null
    if (!jobId) return undefined

    let current = true
    setLoading(true)
    setError(null)

    fetchResult(jobId, 'html', lang, !done)
      .then((text) => {
        if (!current) return
        if (frame.current) frame.current.srcdoc = text
        setLoaded(true)
      })
      .catch((err) => current && setError(err.message))
      .finally(() => current && setLoading(false))

    return () => {
      current = false
    }
    // `done` is deliberately absent: finishing must not reload the frame, it
    // pushes the final data instead.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, lang])

  // Every later layer, and the finished result, as data.
  useEffect(() => {
    if (!jobId || !loaded || pushed.current === seq) return undefined

    let current = true
    fetchResult(jobId, 'json', lang, !done)
      .then((text) => {
        if (!current) return
        pushed.current = seq
        post({ type: 'calltrees:data', data: JSON.parse(text) })
      })
      .catch(() => {
        /* A layer that could not be fetched is a layer not shown; the next one
           will carry the same trees plus more. Nothing to report. */
      })

    return () => {
      current = false
    }
  }, [jobId, loaded, seq, done, lang, post])

  // The frame's side of the conversation.
  useEffect(() => {
    const onMessage = (event) => {
      if (event.source !== frame.current?.contentWindow) return
      const message = event.data
      if (!message || typeof message !== 'object') return

      if (message.type === 'calltrees:ready') {
        // Tell it what this host can do for it. The standalone file never
        // hears this and so never offers to fetch anything.
        announce()
        return
      }
      if (message.type === 'calltrees:transcript' && jobId) {
        fetchTranscript(jobId, message.call_id)
          .then((transcript) =>
            post({
              type: 'calltrees:transcript',
              call_id: message.call_id,
              transcript,
            }),
          )
          .catch((err) =>
            post({
              type: 'calltrees:transcript',
              call_id: message.call_id,
              error: err.message,
            }),
          )
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [jobId, post, announce])

  if (!ready) return null

  // The page is self-contained, so what downloads is a file that works
  // offline. Fetched fresh rather than taken from the frame: what is in the
  // frame may be a forest that is still growing, and a download should be the
  // finished thing whenever there is one.
  const download = async () => {
    try {
      const text = await fetchResult(jobId, 'html', lang, !done)
      const blob = new Blob([text], { type: 'text/html' })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'call_trees.html'
      link.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <section className="panel result">
      <header className="result-bar">
        <p className="hint">
          {done ? t('result.hint') : t('result.live')}
        </p>
        <button type="button" onClick={download} disabled={!loaded}>
          {t('result.download')}
        </button>
      </header>

      {error && <p className="message error-text">{error}</p>}
      {loading && <p className="hint">{t('result.rendering')}</p>}

      <iframe
        ref={frame}
        className="viewer"
        title={t('result.frameTitle')}
        hidden={!loaded}
        // Announced on load as well as in answer to the frame's hello, so a
        // page that said hello before this component was listening still
        // learns that it has a host who can fetch for it.
        onLoad={announce}
        // The page is generated by our own backend and makes no external
        // requests; the sandbox keeps it from touching this app regardless.
        sandbox="allow-scripts"
        // Its "Enlarge" button asks for the real screen. Without this the
        // request is refused and it falls back to filling the frame, which
        // is a much smaller screen than the one you have.
        allow="fullscreen"
        allowFullScreen
      />
    </section>
  )
}
