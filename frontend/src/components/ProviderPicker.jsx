/**
 * Choose which configured CDR provider to query.
 *
 * The list comes from the backend, so the browser never needs to know anything
 * about your network. Each provider declares its own field mapping; it is shown
 * here because a wrong mapping is the usual reason a build comes back empty,
 * and it can be overridden per request without touching server config.
 *
 * Provider names, endpoints and field keys are configuration, not prose: they
 * are never translated, and they stay LTR inside an RTL page.
 */

import { useI18n } from '../i18n.jsx'

export default function ProviderPicker({
  providers,
  value,
  onChange,
  overrides,
  onOverridesChange,
  disabled,
}) {
  const { t } = useI18n()
  const selected = providers.find((provider) => provider.name === value)

  const setOverride = (key, text) => {
    const next = { ...overrides }
    if (text.trim()) next[key] = text.trim()
    else delete next[key]
    onOverridesChange(next)
  }

  return (
    <section className="panel">
      <h2>{t('provider.heading')}</h2>

      {providers.length === 0 ? (
        <p className="hint">{t('provider.none')}</p>
      ) : (
        // No label above it: the panel heading already says Provider, and a
        // second word saying the same thing costs a line of a column that is
        // sized to show everything at once.
        <label className="field" aria-label={t('provider.source')}>
          <select
            value={value}
            onChange={(event) => onChange(event.target.value)}
            disabled={disabled}
            dir="ltr"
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
          {/* A URL or a file path is an LTR run of its own: <bdi> keeps the
              bidi algorithm from reordering its slashes and colons against a
              Hebrew paragraph, without pinning the line to the left.

              It is also arbitrarily long and often has nothing to break at --
              an internal hostname and a path can run to a hundred characters
              with no space in them -- so the styles clamp it and the title
              carries the whole thing for a reader who needs to check a port
              or a path. */}
          <p className="hint endpoint" title={selected.target}>
            <span className="tag">{selected.type}</span>
            <bdi>{selected.target}</bdi>
          </p>

          <details className="mapping">
            <summary>{t('provider.mapping')}</summary>
            <p className="hint">{t('provider.mappingHint')}</p>
            {/* A field may name several keys, tried in order, for a provider
                whose rows are not uniform. Show them all, or the placeholder
                would claim the provider reads a key it might never look at. */}
            {Object.entries(selected.fields).map(([field, key]) => (
              <label className="field" key={field}>
                <span><bdi>{field}</bdi></span>
                <input
                  type="text"
                  dir="ltr"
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
