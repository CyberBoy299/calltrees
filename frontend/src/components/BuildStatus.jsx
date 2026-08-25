/**
 * What the build is doing, and what it found.
 *
 * The progress lines come straight from the library's own progress callback --
 * the same text the CLI prints with -v -- so a slow remote fetch is visible
 * rather than looking like a hang. They are NOT translated: they are the
 * server's log, quoted verbatim, and they stay LTR for the same reason.
 */

import { useI18n } from '../i18n.jsx'

// 'roots' sits next to 'trees' because the two differ on purpose: root calls
// within the linking window of one another are one episode, so one tree.
const TILES = [
  ['calls', 'tile.calls'],
  ['trees', 'tile.trees'],
  ['roots', 'tile.roots'],
  ['depth', 'tile.depth'],
  ['unique_numbers', 'tile.numbers'],
]

/** Precise wall-clock duration: keeps sub-millisecond detail for fast builds,
 *  then rolls up to seconds and minutes. */
function fmtDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '—'
  const ms = seconds * 1000
  if (ms < 1) return `${ms.toFixed(3)}ms`
  if (ms < 100) return `${ms.toFixed(2)}ms`
  if (ms < 1000) return `${ms.toFixed(1)}ms`
  if (seconds < 60) return `${seconds.toFixed(2)}s`
  return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`
}

/** The performance metrics to show for a finished build: runtime plus the
 *  source's fetch counters. Local/in-memory sources report requests and cached
 *  as 0 (nothing was queried); the rest are meaningful for every source. */
function perfItems(job, t) {
  const s = job.source_stats
  const n = (v) => (typeof v === 'number' ? v : '—')
  return [
    ['runtime', fmtDuration(job.finished_at - job.started_at)],
    ['requests', s ? n(s.requests) : 0],
    ['cached', s ? n(s.cache_hits) : 0],
    ['lookups', s ? n(s.lookups) : '—'],
    ['queried', s ? n(s.numbers_fetched) : '—'],
    ['rows', s ? n(s.records_received) : '—'],
  ].map(([key, value]) => [key, value, t(`perf.${key}`), t(`perf.${key}Hint`)])
}

/* What each part of the build is doing, as one pill per part.
 *
 * A build reports one status for up to five separate waits: the forest, then
 * the scores, the cards, the transcripts and the summaries, each a round trip
 * to a different service. The forest lands first and the viewer draws it, so
 * the screen looks finished while three services are still being asked --
 * and the only way to tell used to be to open the progress log and read it.
 *
 * The two states worth keeping apart are "skipped" and "failed": nobody asked
 * versus asked and unanswered. A scoring service that was down must never
 * read as a forest nothing wanted to score.
 *
 * The notes ("36 of 40 call(s)") are the server's own words, like the progress
 * lines, so they are not translated and stay LTR.
 */
function Phases({ phases, t }) {
  const names = Object.keys(phases ?? {})
  // One phase is the plain build, and the heading beside it already says
  // whether that is running or done.
  if (names.length < 2) return null

  return (
    <div className="phases" role="status" aria-label={t('phase.aria')}>
      {names.map((name) => {
        const { state, note } = phases[name]
        const label = `${t(`phase.${name}`)} — ${t(`phase.${state}`)}`
        return (
          <span className={`phase ${state}`} key={name} title={note || label}>
            {state === 'running' ? (
              <span className="spinner" aria-hidden="true" />
            ) : (
              <span className="pmark" aria-hidden="true">
                {MARKS[state] ?? ''}
              </span>
            )}
            <b>{t(`phase.${name}`)}</b>
            <span className="pstate">{t(`phase.${state}`)}</span>
            {note && (
              <span className="pnote" dir="ltr">
                {note}
              </span>
            )}
          </span>
        )
      })}
    </div>
  )
}

// A glyph rather than colour alone: colour is the second signal here, never
// the only one.
const MARKS = {
  pending: '·',
  done: '✓',
  skipped: '–',
  failed: '✕',
}

export default function BuildStatus({ job, error, running }) {
  const { t } = useI18n()

  if (error) {
    return (
      <section className="panel status error">
        <h2>{t('status.failed')}</h2>
        <p>{error}</p>
      </section>
    )
  }

  if (!job) {
    return (
      <section className="panel status idle">
        <p className="hint">{t('status.idle')}</p>
      </section>
    )
  }

  const metrics = job.metrics
  const failed = job.status === 'error'
  // A finished build's numbers are said again, and said better, by the viewer
  // directly below them -- so once there is a forest to look at this band
  // folds into one line and hands the rows it was using to the picture. It
  // loses nothing: the same tiles, the same counters, the same progress log,
  // set small and side by side instead of stacked.
  const slim = job.status === 'done' && !failed

  return (
    <section className={`panel status${failed ? ' error' : ''}${slim ? ' slim' : ''}`}>
      <h2>
        {running && <span className="spinner" aria-hidden="true" />}
        {failed
          ? t('status.failed')
          : job.status === 'done'
            ? t('status.done')
            : t('status.building')}
      </h2>

      {failed && <p className="message">{job.error}</p>}

      <Phases phases={job.phases} t={t} />

      {metrics && metrics.calls > 0 && (
        <div className="tiles">
          {TILES.map(([key, label]) => (
            <div className="tile" key={key}>
              <strong>{metrics[key]}</strong>
              <span>{t(label)}</span>
            </div>
          ))}
        </div>
      )}

      {job.status === 'done' && metrics?.calls === 0 && (
        <p className="message">{t('status.noCalls')}</p>
      )}

      {job.started_at != null && job.finished_at != null && (
        <div className="perf" aria-label={t('status.perfAria')}>
          <span className="perf-h">{t('status.performance')}</span>
          <div className="perf-items">
            {perfItems(job, t).map(([key, value, label, title]) => (
              <div className="perf-item" key={key} title={title}>
                <strong dir="ltr">{value}</strong>
                <span>{label}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {metrics?.truncated_nodes > 0 && (
        <p className="warn">
          {t('status.truncated', { count: metrics.truncated_nodes })}
        </p>
      )}

      {job.progress?.length > 0 && (
        <details open={running || failed}>
          <summary>{t('status.progress')}</summary>
          <pre className="log" dir="ltr">{job.progress.join('\n')}</pre>
        </details>
      )}
    </section>
  )
}
