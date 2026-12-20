import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as api from '../services/api'

/* Chat assistant (docs/api-contract-phase3.md). The reply is produced by a background agent
 * run: the page follows it with useRunStream, then reloads the conversation. */
export const chatKeys = {
  list: ['chat', 'conversations'],
  conversation: (id) => ['chat', 'conversation', id],
  usage: ['chat', 'usage'],
}

export function useConversations() {
  return useQuery({ queryKey: chatKeys.list, queryFn: api.listConversations, staleTime: 30_000 })
}

/** `poll`: reload every few seconds while a reply is pending (a fallback if the live stream drops). */
export function useConversation(id, { poll = false } = {}) {
  return useQuery({
    queryKey: chatKeys.conversation(id),
    queryFn: () => api.getConversation(id),
    enabled: Boolean(id),
    refetchInterval: poll ? 6000 : false,
    retry: (count, error) => error?.status !== 404 && count < 2,
  })
}

export function useChatUsage() {
  return useQuery({ queryKey: chatKeys.usage, queryFn: api.getChatUsage, staleTime: 60_000 })
}

/**
 * Ask a question: creates the conversation first when there is none (the question becomes
 * its title), then POST .../messages -> { conversationId, message_id, run_id }.
 */
export function useAskQuestion() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ conversationId, content }) => {
      if (conversationId) return { conversationId, ...(await api.sendChatMessage(conversationId, content)) }
      const { id } = await api.createConversation()
      try {
        return { conversationId: id, ...(await api.sendChatMessage(id, content)) }
      } catch (error) {
        // e.g. 429 daily limit / 409 no home: don't leave an empty conversation behind.
        api.deleteConversation(id).catch(() => {})
        throw error
      }
    },
    onSuccess: ({ conversationId }) => {
      qc.invalidateQueries({ queryKey: chatKeys.conversation(conversationId) })
      qc.invalidateQueries({ queryKey: chatKeys.list })
      qc.invalidateQueries({ queryKey: chatKeys.usage })
    },
  })
}

export function useDeleteConversation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: api.deleteConversation,
    // The page navigates away first and then drops the cached conversation (removing it while
    // the page still shows it would refetch it and get a 404).
    onSuccess: () => qc.invalidateQueries({ queryKey: chatKeys.list }),
  })
}

export function useSaveMemory() {
  return useMutation({ mutationFn: api.saveMemory })
}
