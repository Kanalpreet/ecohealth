import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as api from '../services/api'

/* Trips, Trip Health Plan, Alerts and alert settings (docs/api-contract-trips-alerts.md). */

export const tripKeys = {
  list: ['trips'],
  detail: (id) => ['trips', id],
  plan: (id) => ['trips', id, 'plan'],
  advice: (id) => ['trips', id, 'advice'],
}
export const alertKeys = {
  all: ['alerts'],
  feed: (type) => ['alerts', type || 'all'],
  settings: ['alert-settings'],
}

/** TripSummary[] */
export function useTrips() {
  return useQuery({ queryKey: tripKeys.list, queryFn: api.listTrips })
}

export function useTrip(id) {
  return useQuery({ queryKey: tripKeys.detail(id), queryFn: () => api.getTrip(id), enabled: Boolean(id) })
}

export function useTripPlan(id) {
  return useQuery({ queryKey: tripKeys.plan(id), queryFn: () => api.getTripPlan(id), enabled: Boolean(id) })
}

export function useTripMutations() {
  const qc = useQueryClient()
  const refresh = () => qc.invalidateQueries({ queryKey: tripKeys.list })
  return {
    create: useMutation({ mutationFn: api.createTrip, onSuccess: refresh }),
    update: useMutation({
      mutationFn: ({ id, changes }) => api.updateTrip(id, changes),
      // The plan and its advice are rebuilt from the changed trip.
      onSuccess: (_d, { id }) => qc.invalidateQueries({ queryKey: tripKeys.detail(id) }).then(refresh),
    }),
    remove: useMutation({ mutationFn: api.deleteTrip, onSuccess: refresh }),
  }
}

/** A traveller's name from the user's members ("Removed member" if it no longer exists). */
export function travellerName(memberId, members) {
  return (members || []).find((m) => m.id === memberId)?.name || 'Removed member'
}

/** Infinite alert feed for one filter. Pages: { items, next_cursor }. */
export function useAlertsFeed(type) {
  return useInfiniteQuery({
    queryKey: alertKeys.feed(type),
    initialPageParam: null,
    queryFn: ({ pageParam }) => api.listAlerts({ type, cursor: pageParam }),
    getNextPageParam: (last) => last.next_cursor || undefined,
    staleTime: 60_000,
  })
}

export function useAlertFeedback() {
  return useMutation({ mutationFn: ({ id, useful }) => api.sendAlertFeedback(id, useful) })
}

export function useAlertSettings() {
  return useQuery({ queryKey: alertKeys.settings, queryFn: api.getAlertSettings })
}

export function useUpdateAlertSettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: api.updateAlertSettings,
    onSuccess: (data) => qc.setQueryData(alertKeys.settings, data),
  })
}
