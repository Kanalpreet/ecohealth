import { useEffect, useId, useRef, useState } from 'react'
import { Link, NavLink, useNavigate, useParams } from 'react-router'
import {
  ArrowLeft, BookmarkPlus, CalendarPlus, Check, ExternalLink, Info, MessageCircle, Plus, SendHorizontal, Sparkles, Trash2, Workflow,
} from 'lucide-react'
import { AgentActivity } from '../../components/agent/AgentActivity'
import { SourceList } from '../../components/advice/SourceList'
import { Button } from '../../components/ui/Button'
import { ErrorState } from '../../components/ui/ErrorState'
import { ConfirmDialog } from '../../components/ui/Modal'
import { Skeleton } from '../../components/ui/Skeleton'
import { chatKeys, useAskQuestion, useChatUsage, useConversation, useConversations, useDeleteConversation, useSaveMemory } from '../../hooks/useChat'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { useMembers } from '../../hooks/useFamily'
import { useToast } from '../../hooks/useToast'
import { cn } from '../../lib/cn'
import { timeAgo } from '../../lib/riskFormat'
import { downloadCalendarEvent } from '../../services/api'
import { useQueryClient } from '@tanstack/react-query'

const MAX_LENGTH = 1000
const DISCLAIMER = 'EcoHealth is a risk-awareness tool, not medical advice and not a diagnosis. In an emergency call 112.'

/** Example questions, using a real family member's name when there is one. */
function suggestions(members) {
  const other = (members || []).find((m) => !m.is_self)?.name
  return [
    other ? `Can ${other} go for a walk now?` : 'Can I go for a walk now?',
    'Why is my risk high today?',
    other ? `What is the best time for ${other} to go outside today?` : 'What is the best time to go outside today?',
    'Is the air safe for exercise this evening?',
  ]
}

/** The backend appends a "From the web:" list to the text; we show web_sources as links instead. */
function splitWebList(content, webSources) {
  if (!webSources?.length) return content
  const at = content.lastIndexOf('From the web:')
  return at > 0 ? content.slice(0, at).trimEnd() : content
}

function formatSlot(start, end) {
  const s = new Date(start)
  const e = new Date(end)
  const day = s.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })
  const time = (d) => d.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })
  return `${day}, ${time(s)} – ${time(e)}`
}

/** "Remember this?" — saved with POST /memory only when the user clicks (never by the assistant). */
function MemorySuggestion({ item }) {
  const save = useSaveMemory()
  const { toast } = useToast()
  const [saved, setSaved] = useState(false)
  async function onSave() {
    try {
      await save.mutateAsync({ member_id: item.member_id, text: item.text, source: 'chat' })
      setSaved(true)
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't save that", description: error.message })
    }
  }
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 rounded-control bg-brand-soft px-3 py-2 text-sm">
      <span className="text-ink">
        <span className="font-semibold">Remember this?</span> {item.member_name ? `${item.member_name}: ` : ''}
        {item.text}
      </span>
      {saved ? (
        <span className="flex items-center gap-1 text-xs font-semibold text-success">
          <Check aria-hidden="true" size={14} /> Saved
        </span>
      ) : (
        <button type="button" onClick={onSave} disabled={save.isPending} className="inline-flex min-h-9 items-center gap-1 rounded-pill px-3 text-xs font-semibold text-accent ring-1 ring-line hover:bg-surface disabled:opacity-60">
          <BookmarkPlus aria-hidden="true" size={14} /> {save.isPending ? 'Saving…' : 'Remember'}
        </button>
      )}
    </li>
  )
}

function CalendarSuggestion({ item }) {
  const { toast } = useToast()
  const [busy, setBusy] = useState(false)
  async function onDownload() {
    setBusy(true)
    try {
      const blob = await downloadCalendarEvent(item)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${item.title.replace(/[^\w -]+/g, '').trim() || 'ecohealth'}.ics`
      a.click()
      URL.revokeObjectURL(url)
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't create the calendar file", description: error.message })
    } finally {
      setBusy(false)
    }
  }
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 rounded-control bg-subtle px-3 py-2 text-sm ring-1 ring-line ring-inset">
      <span className="text-ink">
        <span className="font-semibold">{item.title}</span> · <span className="text-muted">{formatSlot(item.start, item.end)}</span>
      </span>
      <button type="button" onClick={onDownload} disabled={busy} className="inline-flex min-h-9 items-center gap-1 rounded-pill px-3 text-xs font-semibold text-accent ring-1 ring-line hover:bg-surface disabled:opacity-60">
        <CalendarPlus aria-hidden="true" size={14} /> Add to calendar (.ics)
      </button>
    </li>
  )
}

function AssistantMessage({ message }) {
  const [showSteps, setShowSteps] = useState(false)
  const stepsId = useId()
  return (
    <li className="flex max-w-[44rem] flex-col gap-3 self-start rounded-card bg-surface p-4 shadow-card ring-1 ring-line ring-inset">
      <p className="flex items-center gap-1.5 text-xs font-semibold text-accent">
        <Sparkles aria-hidden="true" size={14} /> EcoHealth
      </p>
      <p className="text-sm leading-relaxed whitespace-pre-line text-ink">{splitWebList(message.content, message.web_sources)}</p>

      {message.calendar_suggestions?.length > 0 && (
        <ul className="flex flex-col gap-2">
          {message.calendar_suggestions.map((c) => (
            <CalendarSuggestion key={`${c.title}-${c.start}`} item={c} />
          ))}
        </ul>
      )}
      {message.memory_suggestions?.length > 0 && (
        <ul className="flex flex-col gap-2">
          {message.memory_suggestions.map((m) => (
            <MemorySuggestion key={`${m.member_id}-${m.text}`} item={m} />
          ))}
        </ul>
      )}

      <SourceList sources={message.sources} />
      {message.web_sources?.length > 0 && (
        <div className="border-t border-line pt-3">
          <p className="text-xs font-semibold text-muted">From the web (news only, not medical advice)</p>
          <ul className="mt-1.5 flex flex-col gap-1.5">
            {message.web_sources.map((w) => (
              <li key={w.url} className="text-xs leading-snug">
                <a href={w.url} target="_blank" rel="noopener noreferrer" className="text-accent underline underline-offset-2 hover:text-brand-hover">
                  {w.title}
                  <ExternalLink aria-hidden="true" size={11} className="ml-1 inline align-baseline" />
                  <span className="sr-only"> (opens in a new tab)</span>
                </a>
                {w.published_date && <span className="text-muted"> · {w.published_date}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}

      {message.run_id && (
        <div>
          <button
            type="button"
            aria-expanded={showSteps}
            aria-controls={stepsId}
            onClick={() => setShowSteps((v) => !v)}
            className="inline-flex min-h-9 items-center gap-1.5 text-xs font-semibold text-accent underline-offset-2 hover:underline"
          >
            <Workflow aria-hidden="true" size={14} /> {showSteps ? 'Hide the AI steps' : 'How I got this answer'}
          </button>
          <div id={stepsId}>{showSteps && <AgentActivity runId={message.run_id} className="mt-2" />}</div>
        </div>
      )}
    </li>
  )
}

function UserMessage({ content }) {
  return (
    <li className="max-w-[36rem] self-end rounded-card rounded-br-md bg-brand px-4 py-2.5 text-sm whitespace-pre-line text-white shadow-card">
      {content}
    </li>
  )
}

function ConversationList({ activeId, onNew }) {
  const list = useConversations()
  return (
    <nav aria-label="Conversations" className="flex flex-col gap-3">
      <Button icon={Plus} onClick={onNew}>
        New question
      </Button>
      <h2 className="mt-2 text-xs font-bold tracking-wide text-muted uppercase">Recent</h2>
      {list.isLoading && (
        <div className="flex flex-col gap-2">
          <Skeleton className="h-12" />
          <Skeleton className="h-12" />
        </div>
      )}
      {list.isError && <ErrorState title="Chats didn't load" error={list.error} onRetry={() => list.refetch()} />}
      {list.data?.length === 0 && <p className="text-sm text-muted">No conversations yet.</p>}
      <ul className="flex flex-col gap-1">
        {list.data?.map((c) => (
          <li key={c.id}>
            <NavLink
              to={`/chat/${c.id}`}
              className={cn(
                'flex min-h-12 flex-col justify-center rounded-control px-3 py-2 text-sm hover:bg-subtle',
                c.id === activeId ? 'bg-brand-soft font-semibold text-brand-hover' : 'text-ink',
              )}
            >
              <span className="line-clamp-2">{c.title || 'Untitled'}</span>
              <span className="text-xs font-normal text-muted">{timeAgo(c.updated_at)}</span>
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}

/** /chat and /chat/:conversationId — "Ask EcoHealth" (docs/api-contract-phase3.md). */
export function ChatPage() {
  const { conversationId } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const members = useMembers()
  const usage = useChatUsage()
  const ask = useAskQuestion()
  const remove = useDeleteConversation()
  const { toast } = useToast()
  const [text, setText] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  // The question just sent, shown until the conversation reloads with it (and its run).
  const [sent, setSent] = useState(null)
  const endRef = useRef(null)
  const inputRef = useRef(null)

  // A reply is pending when the last saved message is the user's question (its run is still
  // going). Also true after a page reload mid-answer: the stream replays the run's steps.
  // While a chat is being deleted its query is switched off (no refetch -> no 404).
  const [deletingId, setDeletingId] = useState(null)
  const queryId = conversationId && conversationId !== deletingId ? conversationId : null
  const conversation = useConversation(queryId, { poll: false })
  const messages = conversation.data?.messages || []
  const last = messages[messages.length - 1]
  const savedPendingRun = last?.role === 'user' && last.run_id ? last.run_id : null
  const optimistic = sent && sent.conversationId === conversationId && !messages.some((m) => m.run_id === sent.runId) ? sent : null
  const pendingRunId = savedPendingRun || optimistic?.runId || null
  // Fallback: if the live stream drops, reloading the conversation still picks the reply up.
  useConversation(queryId, { poll: Boolean(pendingRunId) })

  useDocumentTitle(conversation.data?.title ? `${conversation.data.title} · Ask EcoHealth` : 'Ask EcoHealth')

  // Keep the newest message (or the live steps) in view.
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' })
  }, [messages.length, pendingRunId, conversationId])

  function onReplyDone() {
    qc.invalidateQueries({ queryKey: chatKeys.conversation(conversationId) })
    qc.invalidateQueries({ queryKey: chatKeys.list })
    qc.invalidateQueries({ queryKey: chatKeys.usage })
  }

  async function submit(question) {
    const content = (question ?? text).trim()
    if (!content || ask.isPending || pendingRunId) return
    try {
      const result = await ask.mutateAsync({ conversationId, content })
      setSent({ conversationId: result.conversationId, content, runId: result.run_id })
      setText('')
      if (result.conversationId !== conversationId) navigate(`/chat/${result.conversationId}`)
    } catch {
      // shown below the input (ask.error)
    }
  }

  async function deleteChat() {
    setDeletingId(conversationId)
    try {
      await remove.mutateAsync(conversationId)
      setConfirmDelete(false)
      await navigate('/chat')
      qc.removeQueries({ queryKey: chatKeys.conversation(conversationId) })
    } catch (error) {
      setDeletingId(null)
      toast({ tone: 'error', title: "Couldn't delete the conversation", description: error.message })
    }
  }

  function startNew() {
    ask.reset()
    setText('')
    navigate('/chat')
    setTimeout(() => inputRef.current?.focus(), 0)
  }

  const left = usage.data ? Math.max(0, usage.data.limit - usage.data.used) : null
  const busy = ask.isPending || Boolean(pendingRunId)
  const empty = !conversationId || (conversation.isSuccess && messages.length === 0 && !optimistic)

  return (
    <div className="grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
      {/* On phones the list is its own screen (/chat); a conversation gets the full width. */}
      <aside className={cn(conversationId && 'hidden lg:block')}>
        <ConversationList activeId={conversationId} onNew={startNew} />
      </aside>

      <section aria-label="Conversation" className="flex min-w-0 flex-col gap-4">
        <header className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            {conversationId && (
              <Link to="/chat" className="mb-1 inline-flex min-h-11 items-center gap-1.5 font-semibold text-accent lg:hidden">
                <ArrowLeft aria-hidden="true" size={16} /> All chats
              </Link>
            )}
            <h1 className="flex items-center gap-2 text-h2 font-extrabold text-brand-hover">
              <MessageCircle aria-hidden="true" size={26} className="shrink-0" />
              <span className="truncate">{conversationId ? conversation.data?.title || 'Ask EcoHealth' : 'Ask EcoHealth'}</span>
            </h1>
            <p className="mt-1 text-sm text-muted">
              Questions about your family&apos;s climate-health risk today, answered from live data and approved health sources.
            </p>
          </div>
          {conversationId && conversation.data && (
            <Button variant="ghost" icon={Trash2} onClick={() => setConfirmDelete(true)} className="text-danger">
              Delete
            </Button>
          )}
        </header>

        <div className="flex min-h-[50vh] flex-col gap-4 rounded-card border border-line bg-canvas/60 p-4 sm:p-5">
          {conversationId && conversation.isLoading && (
            <div className="flex flex-col gap-3">
              <Skeleton className="h-10 w-2/3 self-end" />
              <Skeleton className="h-28 w-3/4" />
            </div>
          )}
          {conversation.isError &&
            (conversation.error?.status === 404 ? (
              <p className="text-sm text-muted">
                This conversation doesn&apos;t exist any more. <Link to="/chat" className="font-semibold text-accent underline">Start a new one</Link>.
              </p>
            ) : (
              <ErrorState title="This conversation didn't load" error={conversation.error} onRetry={() => conversation.refetch()} />
            ))}

          {empty && !conversation.isError && (
            <div className="flex flex-col items-start gap-3 py-4">
              <p className="flex items-center gap-2 font-semibold text-ink">
                <Sparkles aria-hidden="true" size={18} className="text-accent" /> Try asking
              </p>
              <ul className="flex flex-wrap gap-2">
                {suggestions(members.data).map((q) => (
                  <li key={q}>
                    <button
                      type="button"
                      onClick={() => submit(q)}
                      disabled={busy}
                      className="min-h-11 rounded-pill bg-surface px-4 text-left text-sm font-semibold text-ink ring-1 ring-line hover:bg-brand-soft disabled:opacity-60"
                    >
                      {q}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <ol className="flex flex-col gap-4">
            {messages.map((m) =>
              m.role === 'user' ? <UserMessage key={m.id} content={m.content} /> : <AssistantMessage key={m.id} message={m} />,
            )}
            {optimistic && !messages.some((m) => m.role === 'user' && m.run_id === optimistic.runId) && (
              <UserMessage content={optimistic.content} />
            )}
            {ask.isPending && !optimistic && (
              <li className="self-end text-xs text-muted">Sending…</li>
            )}
          </ol>

          {pendingRunId && (
            <AgentActivity key={pendingRunId} runId={pendingRunId} onDone={onReplyDone} className="max-w-[44rem] bg-surface" />
          )}
          <div ref={endRef} />
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault()
            submit()
          }}
          className="flex flex-col gap-2"
        >
          <label htmlFor="chat-input" className="sr-only">
            Your question
          </label>
          <div className="flex items-end gap-2 rounded-card border border-line-strong bg-surface p-2 focus-within:outline-3 focus-within:outline-focus">
            <textarea
              id="chat-input"
              ref={inputRef}
              rows={2}
              value={text}
              maxLength={MAX_LENGTH}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault()
                  submit()
                }
              }}
              placeholder="e.g. Can my mother go for a walk now?"
              className="min-h-11 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm text-ink outline-none placeholder:text-muted"
            />
            <Button type="submit" icon={SendHorizontal} loading={ask.isPending} disabled={!text.trim() || busy} aria-label="Send question">
              <span className="hidden sm:inline">Ask</span>
            </Button>
          </div>
          {ask.error && (
            <p role="alert" className="flex items-start gap-2 rounded-control bg-risk-moderate p-3 text-sm text-risk-moderate-ink">
              <Info aria-hidden="true" size={16} className="mt-0.5 shrink-0" /> {ask.error.message}
            </p>
          )}
          <p className="flex flex-wrap justify-between gap-2 text-xs text-muted">
            <span>{busy && pendingRunId ? 'Answering… you can follow the steps above.' : 'Enter to send · Shift+Enter for a new line'}</span>
            <span>
              {left !== null && `${left} of ${usage.data.limit} questions left today`}
              {text.length > MAX_LENGTH - 100 && ` · ${text.length}/${MAX_LENGTH}`}
            </span>
          </p>
          <p className="flex items-start gap-2 text-xs text-muted">
            <Info aria-hidden="true" size={14} className="mt-0.5 shrink-0" /> {DISCLAIMER}
          </p>
        </form>
      </section>

      <ConfirmDialog
        open={confirmDelete}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={deleteChat}
        loading={remove.isPending}
        danger
        title="Delete this conversation?"
        description="The questions and answers are removed. Today's question count stays the same."
        confirmLabel="Delete"
      />
    </div>
  )
}
