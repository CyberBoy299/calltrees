/**
 * What the build is doing, and what it found.
 *
 * The progress lines come straight from the library's own progress callback --
 * the same text the CLI prints with -v -- so a slow remote fetch is visible
 * rather than looking like a hang.
 */

// 'roots' sits next to 'trees' because the two differ on purpose: root calls
// within the linking window of one another are one episode, so one tree.
const TILES = [
  ['calls', 'calls'],
  ['trees', 'trees'],
  ['roots', 'root calls'],
  ['depth', 'tiers deep'],
  ['unique_numbers', 'numbers'],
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
function perfItems(job) {
  const s = job.source_stats
  const n = (v) => (typeof v === 'number' ? v : '—')
  return [
    [
      'runtime',
      fmtDuration(job.finished_at - job.started_at),
      'Wall-clock time the build took, from start to finish.',
    ],
    [
      'requests',
      s ? n(s.requests) : 0,
      'Network requests sent to the provider. 0 for a local / in-memory source.',
    ],
    [
      'cached',
      s ? n(s.cache_hits) : 0,
      'Numbers answered from an earlier fetch this build instead of re-queried.',
    ],
    [
      'lookups',
      s ? n(s.lookups) : '—',
      'Batched fetches issued — about one per expansion layer. Scales with max_layers, not tree size.',
    ],
    [
      'queried',
      s ? n(s.numbers_fetched) : '—',
      'Distinct phone numbers looked up across all fetches.',
    ],
    [
      'rows',
      s ? n(s.records_received) : '—',
      'Records the source returned across all fetches.',
    ],
  ]
}

export default function BuildStatus({ job, error, running }) {
  if (error) {
    return (
      <section className="panel status error">
        <h2>Failed</h2>
        <p>{error}</p>
      </section>
    )
  }

  if (!job) {
    return (
      <section className="panel status idle">
        <p className="hint">Pick a provider, set parameters, and run a build.</p>
      </section>
    )
  }

  const metrics = job.metrics
  const failed = job.status === 'error'

  return (
    <section className={`panel status ${failed ? 'error' : ''}`}>
      <h2>
        {running && <span className="spinner" aria-hidden="true" />}
        {failed ? 'Failed' : job.status === 'done' ? 'Done' : 'Building…'}
      </h2>

      {failed && <p className="message">{job.error}</p>}

      {metrics && metrics.calls > 0 && (
        <div className="tiles">
          {TILES.map(([key, label]) => (
            <div className="tile" key={key}>
              <strong>{metrics[key]}</strong>
              <span>{label}</span>
            </div>
          ))}
        </div>
      )}

      {job.status === 'done' && metrics?.calls === 0 && (
        <p className="message">
          No calls matched. Check the anchor time, the seed numbers, and the
          field mapping.
        </p>
      )}

      {job.started_at != null && job.finished_at != null && (
        <div className="perf" aria-label="run performance">
          <span className="perf-h">performance</span>
          <div className="perf-items">
            {perfItems(job).map(([label, value, title]) => (
              <div className="perf-item" key={label} title={title}>
                <strong>{value}</strong>
                <span>{label}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {metrics?.truncated_nodes > 0 && (
        <p className="warn">
          {metrics.truncated_nodes} node(s) hit the fan-out limit and were
          truncated.
        </p>
      )}

      {job.progress?.length > 0 && (
        <details open={running || failed}>
          <summary>Progress</summary>
          <pre className="log">{job.progress.join('\n')}</pre>
        </details>
      )}
    </section>
  )
}
