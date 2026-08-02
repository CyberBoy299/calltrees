/**
 * Choose which configured CDR provider to query.
 *
 * The list comes from the backend, so the browser never needs to know anything
 * about your network. Each provider declares its own field mapping; it is shown
 * here because a wrong mapping is the usual reason a build comes back empty,
 * and it can be overridden per request without touching server config.
 */

export default function ProviderPicker({
  providers,
  value,
  onChange,
  overrides,
  onOverridesChange,
  disabled,
}) {
  const selected = providers.find((provider) => provider.name === value)

  const setOverride = (key, text) => {
    const next = { ...overrides }
    if (text.trim()) next[key] = text.trim()
    else delete next[key]
    onOverridesChange(next)
  }

  return (
    <section className="panel">
      <h2>Provider</h2>

      {providers.length === 0 ? (
        <p className="hint">
          No providers configured. Point <code>CALLTREES_REGISTRY</code> at a
          providers.json on the backend, or use inline records.
        </p>
      ) : (
        <label className="field">
          <span>Source</span>
          <select
            value={value}
            onChange={(event) => onChange(event.target.value)}
            disabled={disabled}
          >
            {providers.map((provider) => (
              <option key={provider.name} value={provider.name}>
                {provider.name}
                {provider.description ? ` — ${provider.description}` : ''}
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
              Which key in this provider&rsquo;s rows holds each field. Change one
              only for this run; leave blank to use the provider&rsquo;s own.
            </p>
            {/* A field may name several keys, tried in order, for a provider
                whose rows are not uniform. Show them all, or the placeholder
                would claim the provider reads a key it might never look at. */}
            {Object.entries(selected.fields).map(([field, key]) => (
              <label className="field" key={field}>
                <span>{field}</span>
                <input
                  type="text"
                  placeholder={Array.isArray(key) ? key.join(' or ') : key}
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
