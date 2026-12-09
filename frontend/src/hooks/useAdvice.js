import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as api from '../services/api'
import { useAgentRun } from './useAgent'
import { tripKeys } from './useTripsAlerts'

/*
 * AI Advice (docs/api-contract-advice.md). The first request of the day generates the
 * advice on the backend (10-20 s), later ones return the stored copy. No automatic retry:
 * a 404/409 is a real state (no members / no home), not a hiccup.
 */
export const adviceKeys = { today: ['advice', 'today'] }

const OPTIONS = { staleTime: 30 * 60_000, retry: false, refetchOnWindowFocus: false }

export function useAdviceToday({ enabled = true } = {}) {
  return useQuery({ queryKey: adviceKeys.today, queryFn: api.getAdviceToday, enabled, ...OPTIONS })
}

export function useTripAdvice(tripId, { enabled = true } = {}) {
  return useQuery({ queryKey: tripKeys.advice(tripId), queryFn: () => api.getTripAdvice(tripId), enabled: Boolean(tripId) && enabled, ...OPTIONS })
}

/** POST /advice/today/refresh; the new advice replaces the cached one. 429 = daily limit. */
export function useRefreshAdvice() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: api.refreshAdviceToday,
    onSuccess: (advice) => qc.setQueryData(adviceKeys.today, advice),
  })
}

export function useAdviceFeedback() {
  return useMutation({ mutationFn: ({ id, useful }) => api.sendAdviceFeedback(id, useful) })
}

/*
 * Advice with the live agent run (POST /agent/... -> stream -> GET the advice).
 * If the agent endpoints don't exist yet (404), these fall back to the plain advice calls,
 * so the screens keep working while the backend catches up.
 */

/**
 * Dashboard: today's advice. On a first load with no advice in the cache, an agent run is
 * started and streamed; `refresh` starts a new run (or, without agents, POST /advice/today/refresh).
 * Returns { query, agentRun, refresh: { mutate, isPending, error } }.
 */
export function useLiveAdviceToday({ enabled }) {
  const qc = useQueryClient()
  const agent = useAgentRun()
  const legacyRefresh = useRefreshAdvice()
  const [ready, setReady] = useState(() => Boolean(qc.getQueryData(adviceKeys.today)))
  const [startError, setStartError] = useState(null)
  const started = useRef(false)
  const { start } = agent

  useEffect(() => {
    if (!enabled || ready || started.current) return
    started.current = true
    start(api.startAdviceRun).then(() => setReady(true)) // done, cached, unavailable or failed: load the advice
  }, [enabled, ready, start])

  const query = useAdviceToday({ enabled: enabled && ready })

  async function refresh() {
    setStartError(null)
    const outcome = await start(api.startAdviceRun)
    if (outcome.unavailable) return legacyRefresh.mutate()
    if (outcome.error && !outcome.runId) return setStartError(outcome.error)
    if (!outcome.aborted) await qc.invalidateQueries({ queryKey: adviceKeys.today })
  }

  return {
    query,
    agentRun: agent.run,
    refresh: { mutate: refresh, isPending: legacyRefresh.isPending, error: startError || legacyRefresh.error },
  }
}

/**
 * Trip page: advice is only requested when the user clicks "Get trip advice" (request()).
 * Returns { query, agentRun, requested, request }.
 */
export function useLiveTripAdvice(tripId) {
  const qc = useQueryClient()
  const agent = useAgentRun()
  const [requested, setRequested] = useState(() => Boolean(qc.getQueryData(tripKeys.advice(tripId))))
  const query = useTripAdvice(tripId, { enabled: requested })
  const { start } = agent

  async function request() {
    const outcome = await start(() => api.startTripAdviceRun(tripId))
    if (!outcome.unavailable && !outcome.cached && !outcome.aborted) qc.removeQueries({ queryKey: tripKeys.advice(tripId) })
    setRequested(true)
  }

  return { query, agentRun: agent.run, requested, request }
}
