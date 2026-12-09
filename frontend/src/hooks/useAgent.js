import { useCallback, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import * as api from '../services/api'

export const agentKeys = { runs: ['agent', 'runs'], run: (id) => ['agent', 'runs', id] }

const isMissing = (error) => error?.status === 404 || error?.status === 501

/**
 * Starts an agent run and follows its live trace (real events only, nothing simulated).
 *   const { run, start } = useAgentRun()
 *   const outcome = await start(() => api.startAdviceRun())
 * `run`: { status: "starting"|"streaming"|"done"|"unavailable"|"error", runId, cached,
 *          events: TraceEvent[], result: "done"|"fallback"|"failed", error, startedAt, finishedAt }
 * `outcome`: { runId, cached } when the run finished (or was cached), { unavailable: true } when
 * the agent endpoints don't exist yet (callers then use the plain advice endpoints), or { error }.
 */
export function useAgentRun() {
  const [run, setRun] = useState(null)
  // Only a new start() aborts the previous stream. (No abort on unmount: React StrictMode's
  // simulated unmount would cut the stream in development; a finished stream ends by itself.)
  const abortRef = useRef(null)

  const start = useCallback(async (startFn) => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setRun({ status: 'starting', events: [], startedAt: Date.now() })

    let started
    try {
      started = await startFn()
    } catch (error) {
      setRun(null) // no panel: the caller shows the error or falls back to the plain advice endpoints
      return isMissing(error) ? { unavailable: true } : { error }
    }

    const runId = started?.run_id
    if (!runId || started.cached) {
      setRun((r) => ({ ...r, status: 'done', runId, cached: true, finishedAt: Date.now() }))
      return { runId, cached: true }
    }

    setRun((r) => ({ ...r, status: 'streaming', runId }))
    try {
      const final = await api.streamAgentRun(runId, {
        signal: controller.signal,
        onEvent: (event) => setRun((r) => (r ? { ...r, events: [...r.events, event] } : r)),
      })
      setRun((r) => ({ ...r, status: 'done', result: final.status, finishedAt: Date.now() }))
      return { runId }
    } catch (error) {
      if (error?.name === 'AbortError') return { aborted: true }
      // The stream failed but the run may still have finished: the advice is loaded anyway.
      setRun((r) => ({ ...r, status: 'error', error }))
      return { runId, error }
    }
  }, [])

  return { run, start }
}

/** Latest runs for the AI Activity Center. */
export function useAgentRuns(limit = 20) {
  return useQuery({ queryKey: [...agentKeys.runs, limit], queryFn: () => api.listAgentRuns(limit), retry: false })
}

/** One run with its plan and full event timeline. */
export function useAgentRunDetail(runId) {
  return useQuery({ queryKey: agentKeys.run(runId), queryFn: () => api.getAgentRun(runId), enabled: Boolean(runId), retry: false })
}
