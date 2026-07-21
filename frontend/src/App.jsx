/**
 * Composition root.
 *
 * The whole app is: pick a service, set parameters, run a build, watch it,
 * look at the result. State lives here and flows down; there is no store and
 * no router on purpose -- one screen does not need either.
 */

import { useEffect, useState } from 'react'
import { listServices } from './api/client.js'
import { useBuild } from './useBuild.js'
import ServicePicker from './components/ServicePicker.jsx'
import ParamsForm, { DEFAULT_PARAMS, toApiParams } from './components/ParamsForm.jsx'
import BuildStatus from './components/BuildStatus.jsx'
import ResultView from './components/ResultView.jsx'

export default function App() {
  const [services, setServices] = useState([])
  const [service, setService] = useState('')
  const [overrides, setOverrides] = useState({})
  const [form, setForm] = useState(DEFAULT_PARAMS)
  const [loadError, setLoadError] = useState(null)

  const { job, error, running, start } = useBuild()

  useEffect(() => {
    listServices()
      .then((found) => {
        setServices(found)
        if (found.length > 0) setService(found[0].name)
      })
      .catch((err) => setLoadError(err.message))
  }, [])

  const submit = (event) => {
    event.preventDefault()
    const payload = { service, params: toApiParams(form) }
    if (Object.keys(overrides).length > 0) payload.fields = overrides
    start(payload)
  }

  const canRun =
    !running && service !== '' && form.phone_numbers_expansion.trim() !== ''

  return (
    <div className="app">
      <header className="masthead">
        <h1>calltrees</h1>
        <p>Chains of calls linked in time, from your CDR services.</p>
      </header>

      {loadError && (
        <p className="panel status error">
          Cannot reach the API: {loadError}
        </p>
      )}

      <div className="layout">
        <form className="controls" onSubmit={submit}>
          <ServicePicker
            services={services}
            value={service}
            onChange={setService}
            overrides={overrides}
            onOverridesChange={setOverrides}
            disabled={running}
          />
          <ParamsForm value={form} onChange={setForm} disabled={running} />
          <button type="submit" className="run" disabled={!canRun}>
            {running ? 'Building…' : 'Build trees'}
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
