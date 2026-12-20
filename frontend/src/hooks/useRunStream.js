import { useEffect, useRef, useState } from 'react'
import * as api from '../services/api'

/**
 * Follow one agent run live: GET /agent/runs/{id}/stream via fetch + ReadableStream
 * (services/api.js streamRun). A finished run replays all its events, so the same hook
 * serves "AI is working…" and "view steps" for an old answer.
 *
 * Returns { events, phase, outcome, error }:
 *   phase: "idle" | "streaming" | "done" | "error"; outcome: the run's final status.
 * onDone(outcome) is called once when the stream says the run has ended.
 */
export function useRunStream(runId, { enabled = true, onDone } = {}) {
  const [state, setState] = useState({ runId: null, events: [], phase: 'idle', outcome: null, error: null })
  const onDoneRef = useRef(onDone)
  useEffect(() => {
    onDoneRef.current = onDone
  })

  useEffect(() => {
    if (!runId || !enabled) return undefined
    const controller = new AbortController()
    // State is keyed by run id: updates for this run start from a clean slate.
    const forRun = (s) => (s.runId === runId ? s : { runId, events: [], phase: 'streaming', outcome: null, error: null })
    api
      .streamRun(runId, {
        signal: controller.signal,
        onEvent: (event) =>
          setState((prev) => {
            const s = forRun(prev)
            return s.events.some((e) => e.seq === event.seq) ? s : { ...s, events: [...s.events, event] }
          }),
      })
      .then((done) => {
        const outcome = done?.status || null
        setState((prev) => ({ ...forRun(prev), phase: 'done', outcome }))
        onDoneRef.current?.(outcome)
      })
      .catch((error) => {
        if (error?.name === 'AbortError') return
        setState((prev) => ({ ...forRun(prev), phase: 'error', error }))
        onDoneRef.current?.(null)
      })
    return () => controller.abort()
  }, [runId, enabled])

  // Never show the previous run's events for a new run id (before the effect resets them).
  if (state.runId !== runId) return { events: [], phase: runId && enabled ? 'streaming' : 'idle', outcome: null, error: null }
  return state
}
