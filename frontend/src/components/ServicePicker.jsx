/**
 * Choose which configured CDR service to query.
 *
 * The list comes from the backend, so the browser never needs to know anything
 * about your network. Each service declares its own field mapping; it is shown
 * here because a wrong mapping is the usual reason a build comes back empty,
 * and it can be overridden per request without touching server config.
 */

export default function ServicePicker({
  services,
  value,
  onChange,
  overrides,
  onOverridesChange,
  disabled,
}) {
  const selected = services.find((service) => service.name === value)

  const setOverride = (key, text) => {
    const next = { ...overrides }
    if (text.trim()) next[key] = text.trim()
    else delete next[key]
    onOverridesChange(next)
  }

  return (
    <section className="panel">
      <h2>Service</h2>

      {services.length === 0 ? (
        <p className="hint">
          No services configured. Point <code>CALLTREES_REGISTRY</code> at a
          services.json on the backend, or use inline records.
        </p>
      ) : (
        <label className="field">
          <span>Source</span>
          <select
            value={value}
            onChange={(event) => onChange(event.target.value)}
            disabled={disabled}
          >
            {services.map((service) => (
              <option key={service.name} value={service.name}>
                {service.name}
                {service.description ? ` — ${service.description}` : ''}
              </option>
            ))}
          </select>
        </label>
      )}

      {selected && (
        <>
          <p className="hint">
            <span className="tag">{selected.type}</span>
            {selected.target}
          </p>

          <details className="mapping">
            <summary>Field mapping</summary>
            <p className="hint">
              Which key in this service&rsquo;s rows holds each field. Change one
              only for this run; leave blank to use the service&rsquo;s own.
            </p>
            {Object.entries(selected.fields).map(([field, key]) => (
              <label className="field" key={field}>
                <span>{field}</span>
                <input
                  type="text"
                  placeholder={key}
                  value={overrides[field] ?? ''}
                  onChange={(event) => setOverride(field, event.target.value)}
                  disabled={disabled}
                />
              </label>
            ))}
          </details>
        </>
      )}
    </section>
  )
}
