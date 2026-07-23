/**
 * What the build is doing, and what it found.
 *
 * The progress lines come straight from the library's own progress callback --
 * the same text the CLI prints with -v -- so a slow remote fetch is visible
 * rather than looking like a hang.
 */

const TILES = [
  ['calls', 'calls'],
  ['trees', 'trees'],
  ['depth', 'tiers deep'],
  ['unique_numbers', 'numbers'],
]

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

      {job.source_stats && (
        <details>
          <summary>Fetch stats</summary>
          <pre className="log">
            {Object.entries(job.source_stats)
              .map(([key, val]) => `${key.padEnd(18)} ${val}`)
              .join('\n')}
          </pre>
        </details>
      )}
    </section>
  )
}
