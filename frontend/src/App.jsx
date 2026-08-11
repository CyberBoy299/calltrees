/**
 * Composition root.
 *
 * The whole app is: pick a provider, set parameters, run a build, watch it,
 * look at the result. State lives here and flows down; there is no store and
 * no router on purpose -- one screen does not need either.
 *
 * Language is the exception: it is read by every component, so it travels
 * through a context (i18n.jsx) rather than down this tree as a prop.
 */

import { useEffect, useState } from 'react'
import { getHealth, listProviders } from './api/client.js'
import { useI18n } from './i18n.jsx'
import { useBuild } from './useBuild.js'
import LanguageToggle from './components/LanguageToggle.jsx'
import ProviderPicker from './components/ProviderPicker.jsx'
import ParamsForm, { DEFAULT_PARAMS, toApiParams } from './components/ParamsForm.jsx'
import BuildStatus from './components/BuildStatus.jsx'
import ResultView from './components/ResultView.jsx'

export default function App() {
  const [providers, setProviders] = useState([])
  const [provider, setProvider] = useState('')
  const [overrides, setOverrides] = useState({})
  const [form, setForm] = useState(DEFAULT_PARAMS)
  const [loadError, setLoadError] = useState(null)
  // Optional server features. Defaults to off, so a server that cannot
  // answer simply shows the baseline UI rather than a broken control.
  const [features, setFeatures] = useState({})

  const { t } = useI18n()
  const { job, error, running, start } = useBuild()

  useEffect(() => {
    listProviders()
      .then((found) => {
        setProviders(found)
        if (found.length > 0) setProvider(found[0].name)
      })
      .catch((err) => setLoadError(err.message))

    getHealth()
      .then((health) => setFeatures(health.features ?? {}))
      .catch(() => setFeatures({}))
  }, [])

  const submit = (event) => {
    event.preventDefault()
    const payload = { provider, params: toApiParams(form) }
    if (Object.keys(overrides).length > 0) payload.fields = overrides
    // A request-level flag, not an analysis parameter -- it changes what is
    // written about the forest, not which forest gets built.
    if (form.summarize && features.summaries) payload.summarize = true
    // Likewise: scoring ranks and colours the forest, it does not change which
    // forest gets built. Gated on the server actually having a scorer, so the
    // flag is never sent to a deployment that would ignore it.
    if (form.score && features.scores) payload.score = true
    start(payload)
  }

  // Runnable with seeds, with circle numbers (each then seeds a tree), or both.
  const canRun =
    !running &&
    provider !== '' &&
    (form.phone_numbers_expansion.trim() !== '' ||
      form.phone_numbers_circle.trim() !== '')

  return (
    <div className="app">
      <header className="masthead">
        <div className="brand">
          {/* The product name is a name, not a word: it stays as it is in
              every language, and stays LTR inside an RTL page. */}
          <h1 dir="ltr">{t('app.title')}</h1>
          <p>{t('app.tagline')}</p>
        </div>
        <LanguageToggle />
      </header>

      {loadError && (
        <p className="panel status error">
          {t('app.apiUnreachable', { detail: loadError })}
        </p>
      )}

      <div className="layout">
        <form className="controls" onSubmit={submit}>
          <ProviderPicker
            providers={providers}
            value={provider}
            onChange={setProvider}
            overrides={overrides}
            onOverridesChange={setOverrides}
            disabled={running}
          />
          <ParamsForm
            value={form}
            onChange={setForm}
            disabled={running}
            summariesAvailable={features.summaries === true}
            scoresAvailable={features.scores === true}
          />
          <button type="submit" className="run" disabled={!canRun}>
            {running ? t('app.running') : t('app.run')}
          </button>
        </form>

        <main className="results">
          <BuildStatus job={job} error={error} running={running} />
          <ResultView job={job} />
        </main>
      </div>
    </div>
  )
}
