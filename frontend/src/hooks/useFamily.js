import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import * as api from '../services/api'
import { queryKeys } from '../lib/queryClient'
import { CONDITIONS, rememberConditions } from '../lib/family'

/*
 * Server state for family members and routines (TanStack Query). Every call goes
 * through services/api.js. Mutations invalidate the affected lists so the UI updates.
 */
export const familyKeys = {
  members: ['members'],
  routines: (memberId) => ['members', memberId, 'routines'],
}

export function useMembers() {
  return useQuery({ queryKey: familyKeys.members, queryFn: api.listMembers })
}

/** Routines for every member, one query each (max 10 members). Returns a map id -> query. */
export function useAllRoutines(members = []) {
  const results = useQueries({
    queries: members.map((m) => ({ queryKey: familyKeys.routines(m.id), queryFn: () => api.listRoutines(m.id) })),
  })
  return Object.fromEntries(members.map((m, i) => [m.id, results[i]]))
}

export function useRoutines(memberId) {
  return useQuery({
    queryKey: familyKeys.routines(memberId),
    queryFn: () => api.listRoutines(memberId),
    enabled: Boolean(memberId),
  })
}

export function useMemberMutations() {
  const qc = useQueryClient()
  const refresh = () => qc.invalidateQueries({ queryKey: familyKeys.members })
  return {
    create: useMutation({ mutationFn: api.createMember, onSuccess: refresh }),
    update: useMutation({
      mutationFn: ({ id, changes }) => api.updateMember(id, changes),
      onSuccess: (_m, { id }) => {
        qc.invalidateQueries({ queryKey: ['members', id, 'climate-profile'] })
        refresh()
      },
    }),
    remove: useMutation({
      mutationFn: (id) => api.deleteMember(id),
      onSuccess: (_data, id) => {
        qc.removeQueries({ queryKey: familyKeys.routines(id) })
        refresh()
      },
    }),
  }
}

export function useRoutineMutations(memberId) {
  const qc = useQueryClient()
  const refresh = () => qc.invalidateQueries({ queryKey: familyKeys.routines(memberId) })
  return {
    create: useMutation({ mutationFn: (body) => api.createRoutine(memberId, body), onSuccess: refresh }),
    update: useMutation({ mutationFn: ({ id, changes }) => api.updateRoutine(memberId, id, changes), onSuccess: refresh }),
    remove: useMutation({ mutationFn: (id) => api.deleteRoutine(memberId, id), onSuccess: refresh }),
  }
}

/** PATCH /me and keep the cached user in sync (name, timezone, home location, emergency contacts). */
export function useUpdateMe() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: api.updateMe,
    onSuccess: (user) => {
      qc.setQueryData(queryKeys.me, user)
      qc.invalidateQueries({ queryKey: ['me', 'emergency'] })
    },
  })
}

/**
 * Condition picker list (GET /conditions). If the endpoint is missing or fails, the small
 * built-in list (lib/family.js CONDITIONS) is used and `fallback` is true.
 */
export function useConditions() {
  const query = useQuery({
    queryKey: ['conditions'],
    queryFn: async () => {
      const list = await api.listConditions()
      rememberConditions(list)
      return list
    },
    staleTime: 60 * 60_000,
    retry: false,
  })
  const fallback = query.isError
  return { list: query.data?.length ? query.data : CONDITIONS, fallback, isLoading: query.isLoading }
}

/** Accept some of the member's condition_suggestions; the updated member is returned. */
export function useAcceptSuggestions() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ memberId, codes }) => api.acceptConditionSuggestions(memberId, codes),
    onSuccess: (_member, { memberId }) => {
      qc.invalidateQueries({ queryKey: familyKeys.members })
      qc.invalidateQueries({ queryKey: ['members', memberId, 'climate-profile'] })
    },
  })
}

export function useClimateProfile(memberId) {
  return useQuery({
    queryKey: ['members', memberId, 'climate-profile'],
    queryFn: () => api.getClimateProfile(memberId),
    enabled: Boolean(memberId),
    retry: false,
  })
}

/** Nearest hospitals to home + the user's emergency contacts (GET /me/emergency). */
export function useEmergency({ enabled = true } = {}) {
  return useQuery({ queryKey: ['me', 'emergency'], queryFn: api.getEmergency, enabled, retry: false, staleTime: 10 * 60_000 })
}
