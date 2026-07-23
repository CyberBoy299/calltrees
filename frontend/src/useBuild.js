/**
 * The job lifecycle, as one hook.
 *
 * Builds run in the background on the server, so the UI's job is: POST once,
 * then poll until the status settles. Polling (rather than the SSE stream) is
 * used because it is the same code path whether or not a proxy in front of the
 * service buffers event streams -- and a build reports progress in whole
 * layers, not continuously, so a twice-a-second poll loses nothing.
 */

import { useCallback, useEffect, useRef, useState } from 'react'
import { createBuild, getBuild } from './api/client.js'

const POLL_MS = 500

export function useBuild() {
  const [job, setJob] = useState(null)
  const [error, setError] = useState(null)
  const [starting, setStarting] = useState(false)
  const timer = useRef(null)

  const stopPolling = useCallback(() => {
    if (timer.current) {
      clearInterval(timer.current)
      timer.current = null
    }
  }, [])

  // Never leave an interval running behind an unmounted component.
  useEffect(() => stopPolling, [stopPolling])

  const start = useCallback(
    async (payload) => {
      stopPolling()
      setError(null)
      setJob(null)
      setStarting(true)

      try {
        const { id } = await createBuild(payload)

        const poll = async () => {
          try {
            const snapshot = await getBuild(id)
            setJob(snapshot)
            if (snapshot.status === 'done' || snapshot.status === 'error') {
              stopPolling()
            }
          } catch (err) {
            setError(err.message)
            stopPolling()
          }
        }

        await poll()
        if (!timer.current) timer.current = setInterval(poll, POLL_MS)
      } catch (err) {
        // A rejected POST is a configuration problem -- bad provider name,
        // invalid parameters -- and is reported as-is.
        setError(err.message)
      } finally {
        setStarting(false)
      }
    },
    [stopPolling],
  )

  const running =
    starting || (job !== null && job.status !== 'done' && job.status !== 'error')

  return { job, error, running, start }
}
