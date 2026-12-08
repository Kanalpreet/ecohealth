import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as api from '../services/api'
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

export function useTripAdvice(tripId) {
  return useQuery({ queryKey: tripKeys.advice(tripId), queryFn: () => api.getTripAdvice(tripId), enabled: Boolean(tripId), ...OPTIONS })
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
