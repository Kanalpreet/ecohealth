import { useState } from 'react'
import { Link } from 'react-router'
import { BookOpen, Bookmark, Check, ExternalLink, Network, X } from 'lucide-react'
import { useCreateMemory } from '../../hooks/useChat'
import { useToast } from '../../hooks/useToast'
import { cn } from '../../lib/cn'

function SourceChip({ source }) {
  const label = source.title || source.publisher || 'Source'
  const cls = 'inline-flex max-w-full items-center gap-1 rounded-pill bg-surface px-2.5 py-1 text-xs font-semibold ring-1 ring-line ring-inset'
  return source.url ? (
    <a href={source.url} target="_blank" rel="noopener noreferrer" title={source.publisher || undefined} className={cn(cls, 'text-accent hover:bg-subtle')}>
      <span className="truncate">{label}</span>
      <ExternalLink aria-hidden="true" size={11} className="shrink-0" />
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  ) : (
    <span title={source.publisher || undefined} className={cn(cls, 'text-ink')}>
      <span className="truncate">{label}</span>
    </span>
  )
}

/** "Remember this? Papa walks at 6 AM" with Save (POST /memory) / Dismiss. */
function MemorySuggestion({ suggestion }) {
  const { toast } = useToast()
  const save = useCreateMemory()
  const [state, setState] = useState('open') // open | saved | dismissed
  if (state === 'dismissed') return null

  const name = suggestion.member_name
  const text = name && !suggestion.text.toLowerCase().includes(name.toLowerCase()) ? `${name}: ${suggestion.text}` : suggestion.text

  async function onSave() {
    try {
      await save.mutateAsync({ memberId: suggestion.member_id, text: suggestion.text })
      setState('saved')
    } catch (error) {
      const missing = error?.status === 404 || error?.status === 501
      toast({ tone: 'error', title: "Couldn't save this", description: missing ? 'Memory isn’t available yet. Please try again later.' : error.message })
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-control bg-brand-soft px-3 py-2 text-sm ring-1 ring-mint ring-inset">
      <Bookmark aria-hidden="true" size={15} className="shrink-0 text-accent" />
      <span className="min-w-0 flex-1 text-ink">
        {state === 'saved' ? <span className="font-semibold text-accent">Saved:</span> : <span className="font-semibold">Remember this?</span>} {text}
      </span>
      {state === 'open' && (
        <span className="flex gap-1.5">
          <button type="button" onClick={onSave} disabled={save.isPending} className="inline-flex min-h-9 items-center gap-1 rounded-pill bg-brand px-3 text-xs font-semibold text-white hover:bg-brand-hover disabled:opacity-60">
            <Check aria-hidden="true" size={13} /> Save
          </button>
          <button type="button" onClick={() => setState('dismissed')} className="inline-flex min-h-9 items-center gap-1 rounded-pill px-3 text-xs font-semibold text-ink ring-1 ring-line-strong/50 hover:bg-surface">
            <X aria-hidden="true" size={13} /> Dismiss
          </button>
        </span>
      )}
    </div>
  )
}

/** One chat message. User: right-aligned bubble. Assistant: reply, source chips, "View steps", memory suggestions. */
export function ChatMessage({ message }) {
  if (message.role === 'user') {
    return (
      <li className="flex justify-end">
        <p className="max-w-[85%] rounded-card rounded-br-md bg-brand px-4 py-2.5 text-sm whitespace-pre-wrap text-white">{message.content}</p>
      </li>
    )
  }
  return (
    <li className="flex flex-col gap-2">
      <div className="max-w-[92%] rounded-card rounded-bl-md bg-surface px-4 py-3 text-sm whitespace-pre-wrap text-ink shadow-card ring-1 ring-line">{message.content}</div>
      {(message.sources?.length > 0 || message.run_id) && (
        <div className="flex flex-wrap items-center gap-1.5">
          {message.sources?.length > 0 && <BookOpen aria-hidden="true" size={14} className="text-muted" />}
          {(message.sources || []).map((s, i) => (
            <SourceChip key={`${s.title}-${i}`} source={s} />
          ))}
          {message.run_id && (
            <Link to={`/ai-activity/${message.run_id}`} className="inline-flex min-h-9 items-center gap-1 px-1.5 text-xs font-semibold text-accent underline-offset-4 hover:underline">
              <Network aria-hidden="true" size={13} /> View steps
            </Link>
          )}
        </div>
      )}
      {(message.memory_suggestions || []).map((s, i) => (
        <MemorySuggestion key={`${message.id}-${i}`} suggestion={s} />
      ))}
    </li>
  )
}
