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

  // The last build that finished with calls in it -- what a re-run runs on.
  // Kept across the next build so the button does not vanish the moment you
  // press it, and cleared only when a build lands that has nothing to re-run.
  const [lastBuild, setLastBuild] = useState(null)

  const { t } = useI18n()
  const { job, error, running, start } = useBuild()

  useEffect(() => {
    if (job?.status === 'done') {
      setLastBuild((job.metrics?.calls ?? 0) > 0 ? job.id : null)
    }
  }, [job?.status, job?.id, job?.metrics?.calls])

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

  /** The commentaries: request-level flags, not analysis parameters. None of
   *  them changes which forest gets built, only what is written about it, and
   *  each is gated on the server actually having the service -- so a flag is
   *  never sent to a deployment that would ignore it. */
  const commentaries = (payload) => {
    if (form.summarize && features.summaries) payload.summarize = true
    if (form.score && features.scores) payload.score = true
    if (form.identify && features.identities) payload.identify = true
    if (form.transcribe && features.transcripts) payload.transcribe = true
    // Only with scoring, because that is the only request it goes into.
    if (payload.score && form.package_id.trim()) {
      payload.package_id = form.package_id.trim()
    }
    return payload
  }

  const submit = (event) => {
    event.preventDefault()
    const payload = commentaries({ provider, params: toApiParams(form) })
    if (Object.keys(overrides).length > 0) payload.fields = overrides
    start(payload)
  }

  /* Ask the same question differently, without asking the provider again.
   *
   * Most of what happens after a build is not a new question: a wider window,
   * a shape filter, the other direction, scores this time. Every one of those
   * used to mean fetching the same calls all over again -- minutes of
   * rate-limited traffic to re-derive rows we were still holding. This runs
   * the whole pipeline over the calls the last build already has, so it costs
   * no provider traffic and lands in milliseconds.
   *
   * It cannot reach data that was never fetched -- a wider time range or more
   * layers will find less, not more -- which is the honest trade and the
   * reason the ordinary Run button is still the one on the left.
   */
  const rerun = () => {
    if (!lastBuild) return
    start(commentaries({ from_build: lastBuild, params: toApiParams(form) }))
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
            identitiesAvailable={features.identities === true}
            transcriptsAvailable={features.transcripts === true}
          />
          <button type="submit" className="run" disabled={!canRun}>
            {running ? t('app.running') : t('app.run')}
          </button>
          {lastBuild && (
            <div className="rerun">
              <button type="button" onClick={rerun} disabled={running}>
                {t('app.rerun')}
              </button>
              <small>{t('app.rerunHint')}</small>
            </div>
          )}
        </form>

        <main className="results">
          <BuildStatus job={job} error={error} running={running} />
          <ResultView job={job} />
        </main>
      </div>
    </div>
  )
}
