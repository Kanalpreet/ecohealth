import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Info, MessageCircle, Plus, Send, Trash2 } from 'lucide-react'
import { AgentRunPanel } from '../../components/agent/AgentRunPanel'
import { ChatMessage } from '../../components/chat/ChatMessage'
import { ConfirmDialog } from '../../components/ui/Modal'
import { ErrorState } from '../../components/ui/ErrorState'
import { Skeleton } from '../../components/ui/Skeleton'
import { useAgentRun } from '../../hooks/useAgent'
import { useAuth } from '../../hooks/useAuth'
import { chatKeys, isMissing, useChatUsage, useConversation, useConversations, useCreateConversation, useDeleteConversation } from '../../hooks/useChat'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { useMembers } from '../../hooks/useFamily'
import { useToast } from '../../hooks/useToast'
import { cn } from '../../lib/cn'
import * as api from '../../services/api'

const MAX_CHARS = 1000

function resetTime(iso, timezone) {
  if (!iso) return null
  try {
    return new Date(iso).toLocaleTimeString('en-IN', { timeZone: timezone, hour: 'numeric', minute: '2-digit' })
  } catch {
    return null
  }
}

/** Starter questions; the walk question uses a real family member's name when there is one. */
function starterQuestions(members) {
  const other = (members || []).find((m) => !m.is_self)
  return [
    other ? `Can ${other.name} go for a walk now?` : 'Can I go for a walk now?',
    'Why is my risk high today?',
    'What should we carry for a trek to Leh?',
    'When is the best time to go out?',
  ]
}

function UsageLine({ usage }) {
  if (!usage.data) return null
  const { used, limit } = usage.data
  if (typeof used !== 'number' || typeof limit !== 'number') return null
  return (
    <p className="text-xs text-muted">
      {Math.max(0, limit - used)} of {limit} questions left today
    </p>
  )
}

/**
 * /chat and /chat/:conversationId: "Ask EcoHealth". Left: conversations (New chat, delete).
 * Right: messages. Sending shows the user's message at once, then a compact live agent panel
 * (the real run, streamed); when the run is done the conversation is reloaded to show the reply.
 */
export function ChatPage() {
  useDocumentTitle('Ask EcoHealth')
  const { conversationId } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { toast } = useToast()
  const { user } = useAuth()
  const timezone = user?.timezone || 'Asia/Kolkata'
  const members = useMembers()
  const conversations = useConversations()
  const conversation = useConversation(conversationId)
  const usage = useChatUsage()
  const create = useCreateConversation()
  const remove = useDeleteConversation()
  const agent = useAgentRun()
  const [text, setText] = useState('')
  const [pending, setPending] = useState(null) // { conversationId, content } while a reply is being made
  const [sendError, setSendError] = useState(null)
  const [deleting, setDeleting] = useState(null)
  const endRef = useRef(null)

  const messages = conversation.data?.messages || []
  const showPending = pending && pending.conversationId === conversationId
  const busy = Boolean(pending)
  const limitReached = usage.data && typeof usage.data.limit === 'number' && usage.data.used >= usage.data.limit

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages.length, showPending, agent.run?.events?.length])

  async function send(content) {
    const question = content.trim()
    if (!question || busy) return
    setSendError(null)
    let id = conversationId
    try {
      if (!id) {
        const created = await create.mutateAsync(question.slice(0, 60))
        id = created.id
        navigate(`/chat/${id}`)
      }
    } catch (error) {
      setSendError(isMissing(error) ? "Ask EcoHealth isn't available yet. Please try again later." : error.message)
      return
    }
    setText('')
    setPending({ conversationId: id, content: question })
    const outcome = await agent.start(() => api.sendChatMessage(id, question))
    if (outcome.unavailable || (outcome.error && !outcome.runId)) {
      const error = outcome.error
      if (error?.status === 429) {
        const at = resetTime(usage.data?.resets_at, timezone)
        setSendError(`You've used all of today's questions${usage.data?.limit ? ` (${usage.data.limit})` : ''}.${at ? ` You can ask again at ${at}.` : ' You can ask again tomorrow.'}`)
      } else {
        setSendError(outcome.unavailable ? "Ask EcoHealth isn't available yet. Please try again later." : error?.message || "Your question couldn't be sent.")
      }
      setText(question)
      setPending(null)
      qc.invalidateQueries({ queryKey: chatKeys.usage })
      return
    }
    await qc.invalidateQueries({ queryKey: chatKeys.conversation(id) })
    qc.invalidateQueries({ queryKey: chatKeys.list })
    qc.invalidateQueries({ queryKey: chatKeys.usage })
    setPending(null)
  }

  async function confirmDelete() {
    try {
      await remove.mutateAsync(deleting.id)
      if (deleting.id === conversationId) navigate('/chat')
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't delete the chat", description: error.message })
    }
    setDeleting(null)
  }

  function onKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send(text)
    }
  }

  const listMissing = isMissing(conversations.error)
  const list = conversations.data || []
  const empty = !conversationId || (conversation.isSuccess && messages.length === 0 && !showPending)

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="flex items-center gap-3 text-h1 font-extrabold text-brand-hover">
          <MessageCircle aria-hidden="true" size={32} className="shrink-0" /> Ask EcoHealth
        </h1>
        <p className="mt-1 text-muted">Ask about your family&apos;s climate-health risk, safe times to go out or a trip.</p>
      </div>

      {listMissing ? (
        <p className="rounded-card bg-subtle p-4 text-sm text-muted ring-1 ring-line ring-inset">Ask EcoHealth isn&apos;t available yet. Please check back later.</p>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[17rem_1fr]">
          {/* ---- Conversations ---- */}
          <aside aria-label="Conversations" className={cn('flex flex-col gap-3', conversationId && 'hidden lg:flex')}>
            <Link
              to="/chat"
              className="inline-flex min-h-11 items-center justify-center gap-2 rounded-pill bg-brand px-4 text-sm font-semibold text-white shadow-card hover:bg-brand-hover"
            >
              <Plus aria-hidden="true" size={16} /> New chat
            </Link>
            {conversations.isLoading && <Skeleton className="h-32 w-full" />}
            {conversations.isError && <ErrorState title="Chats didn't load" error={conversations.error} onRetry={() => conversations.refetch()} />}
            {conversations.isSuccess && list.length === 0 && <p className="text-sm text-muted">No chats yet.</p>}
            <ul className="flex flex-col gap-1">
              {list.map((c) => (
                <li key={c.id} className="flex items-center gap-1">
                  <Link
                    to={`/chat/${c.id}`}
                    aria-current={c.id === conversationId ? 'page' : undefined}
                    className={cn(
                      'min-h-11 min-w-0 flex-1 truncate rounded-control px-3 py-2.5 text-sm font-semibold',
                      c.id === conversationId ? 'bg-brand-soft text-brand-hover' : 'text-ink hover:bg-subtle',
                    )}
                  >
                    {c.title || 'Untitled chat'}
                  </Link>
                  <button
                    type="button"
                    onClick={() => setDeleting(c)}
                    aria-label={`Delete chat: ${c.title || 'Untitled chat'}`}
                    className="flex size-11 shrink-0 items-center justify-center rounded-control text-muted hover:bg-subtle hover:text-danger"
                  >
                    <Trash2 aria-hidden="true" size={15} />
                  </button>
                </li>
              ))}
            </ul>
          </aside>

          {/* ---- Messages ---- */}
          <section aria-label="Messages" className="flex min-w-0 flex-col gap-4 rounded-card border border-line bg-surface/60 p-4 shadow-card sm:p-5">
            {conversationId && (
              <Link to="/chat" className="inline-flex min-h-11 items-center gap-1.5 self-start text-sm font-semibold text-accent lg:hidden">
                <ArrowLeft aria-hidden="true" size={15} /> All chats
              </Link>
            )}
            {conversationId && conversation.isLoading && <Skeleton className="h-40 w-full" />}
            {conversationId && conversation.isError && (
              <ErrorState title={isMissing(conversation.error) ? 'This chat was not found' : "This chat didn't load"} error={conversation.error} onRetry={() => conversation.refetch()} />
            )}

            {empty && !conversation.isLoading && (
              <div className="flex flex-col items-center gap-4 py-6 text-center">
                <p className="font-semibold text-ink">Try asking:</p>
                <ul className="flex w-full max-w-xl flex-col gap-2">
                  {starterQuestions(members.data).map((q) => (
                    <li key={q}>
                      <button
                        type="button"
                        onClick={() => send(q)}
                        disabled={busy || limitReached}
                        className="min-h-11 w-full rounded-card bg-surface px-4 py-2.5 text-left text-sm font-semibold text-ink ring-1 ring-line hover:bg-subtle disabled:opacity-60"
                      >
                        {q}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <ol className="flex flex-col gap-4">
              {messages.map((m) => (
                <ChatMessage key={m.id} message={m} />
              ))}
              {showPending && (
                <>
                  <ChatMessage message={{ id: 'pending', role: 'user', content: pending.content }} />
                  <li>
                    <AgentRunPanel run={agent.run} compact />
                  </li>
                </>
              )}
            </ol>
            <div ref={endRef} />

            {sendError && (
              <p role="alert" className="flex items-start gap-2 rounded-control bg-risk-moderate p-3 text-sm text-risk-moderate-ink">
                <Info aria-hidden="true" size={16} className="mt-0.5 shrink-0" /> {sendError}
              </p>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault()
                send(text)
              }}
              className="flex flex-col gap-1.5"
            >
              <label htmlFor="chat-input" className="sr-only">
                Your question
              </label>
              <div className="flex items-end gap-2">
                <textarea
                  id="chat-input"
                  rows={2}
                  maxLength={MAX_CHARS}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={onKeyDown}
                  placeholder={limitReached ? "You've used today's questions." : 'Ask a question… (Enter to send, Shift+Enter for a new line)'}
                  disabled={limitReached}
                  className="block min-h-11 w-full resize-y rounded-control border border-line-strong bg-surface px-3 py-2 text-base text-ink placeholder:text-muted focus-visible:border-focus focus-visible:ring-3 focus-visible:ring-focus/40 focus-visible:outline-none disabled:bg-subtle"
                />
                <button
                  type="submit"
                  disabled={!text.trim() || busy || limitReached}
                  aria-label="Send"
                  className="flex size-11 shrink-0 items-center justify-center rounded-pill bg-brand text-white shadow-card hover:bg-brand-hover disabled:opacity-50"
                >
                  <Send aria-hidden="true" size={17} />
                </button>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <UsageLine usage={usage} />
                <span className="text-xs text-muted tabular-nums">
                  {text.length}/{MAX_CHARS}
                </span>
              </div>
            </form>

            <p className="flex items-start gap-2 border-t border-line pt-3 text-xs text-muted">
              <Info aria-hidden="true" size={14} className="mt-0.5 shrink-0" />
              EcoHealth is a risk-awareness tool, not medical advice. In an emergency, call 112.
            </p>
          </section>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(deleting)}
        onCancel={() => setDeleting(null)}
        onConfirm={confirmDelete}
        loading={remove.isPending}
        danger
        title="Delete this chat?"
        description="The chat and its messages will be removed."
        confirmLabel="Delete chat"
      />
    </div>
  )
}
