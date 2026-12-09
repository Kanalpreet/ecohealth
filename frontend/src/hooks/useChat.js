import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as api from '../services/api'

/* Chat assistant ("Ask EcoHealth") and memory. No automatic retries: a 404 means the feature
 * isn't available yet and is shown as a friendly message. */
export const chatKeys = {
  list: ['chat', 'conversations'],
  conversation: (id) => ['chat', 'conversations', id],
  usage: ['chat', 'usage'],
  memory: ['memory'],
}

export const isMissing = (error) => error?.status === 404 || error?.status === 501

export function useConversations() {
  return useQuery({ queryKey: chatKeys.list, queryFn: api.listConversations, retry: false })
}

export function useConversation(id) {
  return useQuery({ queryKey: chatKeys.conversation(id), queryFn: () => api.getConversation(id), enabled: Boolean(id), retry: false })
}

export function useChatUsage() {
  return useQuery({ queryKey: chatKeys.usage, queryFn: api.getChatUsage, retry: false, staleTime: 30_000 })
}

export function useCreateConversation() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: (title) => api.createConversation(title), onSuccess: () => qc.invalidateQueries({ queryKey: chatKeys.list }) })
}

export function useDeleteConversation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: api.deleteConversation,
    onSuccess: (_d, id) => {
      qc.removeQueries({ queryKey: chatKeys.conversation(id) })
      qc.invalidateQueries({ queryKey: chatKeys.list })
    },
  })
}

export function useMemory() {
  return useQuery({ queryKey: chatKeys.memory, queryFn: api.listMemory, retry: false })
}

export function useCreateMemory() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: api.createMemory, onSuccess: () => qc.invalidateQueries({ queryKey: chatKeys.memory }) })
}

export function useDeleteMemory() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: api.deleteMemory, onSuccess: () => qc.invalidateQueries({ queryKey: chatKeys.memory }) })
}
