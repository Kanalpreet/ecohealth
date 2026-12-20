import { useId, useState } from 'react'
import { BookOpen, Check, ExternalLink, Info, RefreshCw, ShieldCheck, Sparkles, ThumbsDown, ThumbsUp, X } from 'lucide-react'
import { useAdviceFeedback } from '../../hooks/useAdvice'
import { useToast } from '../../hooks/useToast'
import { cn } from '../../lib/cn'
import { factorLabel } from '../../lib/riskFormat'
import { ErrorState } from '../ui/ErrorState'
import { RiskBadge } from '../ui/RiskBadge'
import { Skeleton } from '../ui/Skeleton'
import { Spinner } from '../ui/Spinner'

const FALLBACK_DISCLAIMER = 'EcoHealth is a risk-awareness tool, not medical advice and not a diagnosis.'
const REFRESH_LIMIT_MESSAGE = "You've refreshed today's advice 3 times. You can refresh it again tomorrow."

/** Useful / Not useful for one stored advice (remounted per advice version, so it resets). */
function AdviceFeedback({ adviceId }) {
  const { toast } = useToast()
  const send = useAdviceFeedback()
  const [given, setGiven] = useState(null)

  async function vote(useful) {
    try {
      await send.mutateAsync({ id: adviceId, useful })
      setGiven(useful)
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't send feedback", description: error.message })
    }
  }

  if (given !== null) {
    return (
      <p className="flex items-center gap-1.5 text-sm font-semibold text-accent">
        <Check aria-hidden="true" size={16} /> Thanks for the feedback
      </p>
    )
  }
  const btn = 'inline-flex min-h-11 items-center gap-1.5 rounded-pill px-4 text-sm font-semibold text-ink ring-1 ring-line-strong/50 hover:bg-subtle disabled:opacity-60'
  return (
    <div role="group" aria-label="Was this advice useful?" className="flex flex-wrap items-center gap-2">
      <span className="text-sm text-muted">Was this advice useful?</span>
      <button type="button" className={btn} onClick={() => vote(true)} disabled={send.isPending}>
        <ThumbsUp aria-hidden="true" size={16} /> Useful
      </button>
      <button type="button" className={btn} onClick={() => vote(false)} disabled={send.isPending}>
        <ThumbsDown aria-hidden="true" size={16} /> Not useful
      </button>
    </div>
  )
}

/**
 * "Do" (green check) or "Don't" (red cross) list in a tinted panel. Stacked, full width:
 * side-by-side columns inside a half-width card made every line wrap after 2-3 words.
 * The heading carries the meaning, not only colour.
 */
function AdviceList({ title, items, icon: Icon, tone }) {
  if (!items?.length) return null
  const styles = tone === 'do'
    ? { panel: 'bg-success-soft ring-success/20', head: 'text-success', icon: 'text-success' }
    : { panel: 'bg-danger-soft ring-danger/20', head: 'text-danger', icon: 'text-danger' }
  return (
    <div className={cn('rounded-control p-3 ring-1 ring-inset', styles.panel)}>
      <h4 className={cn('flex items-center gap-1.5 text-sm font-bold', styles.head)}>
        <Icon aria-hidden="true" size={16} strokeWidth={2.75} />
        {title}
      </h4>
      <ul className="mt-2 flex flex-col gap-1.5">
        {items.map((item) => (
          <li key={item} className="flex items-start gap-2 text-sm text-ink">
            <span aria-hidden="true" className={cn('mt-2 size-1.5 shrink-0 rounded-full bg-current', styles.icon)} />
            {item}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** One family member / traveller: name, level, Do / Don't lists (or plain actions), why, sources. */
function MemberAdvice({ card, name }) {
  return (
    <li className="flex flex-col gap-3 rounded-card bg-surface p-4 ring-1 ring-line ring-inset">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-bold text-ink">{name}</h3>
        <RiskBadge level={card.level} score={card.score} size="sm" />
      </div>
      {card.top_factors?.length > 0 && <p className="text-xs text-muted">Main factors: {card.top_factors.map(factorLabel).join(', ')}</p>}

      {card.dos?.length || card.donts?.length ? (
        <div className="flex flex-col gap-2.5">
          <AdviceList title="Do" items={card.dos} icon={Check} tone="do" />
          <AdviceList title="Don't" items={card.donts} icon={X} tone="dont" />
        </div>
      ) : (
        <ul className="flex flex-col gap-2">
          {(card.actions || []).map((action) => (
            <li key={action} className="flex items-start gap-2 text-sm text-ink">
              <Check aria-hidden="true" size={16} className="mt-0.5 shrink-0 text-accent" />
              {action}
            </li>
          ))}
        </ul>
      )}

      {card.why && (
        <p className="border-l-2 border-line-strong/40 pl-3 text-sm text-ink">
          <span className="font-semibold">Why: </span>
          {card.why}
        </p>
      )}

      {card.sources?.length > 0 && (
        <div className="mt-auto border-t border-line pt-3">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-muted">
            <BookOpen aria-hidden="true" size={13} /> Based on
          </p>
          {/* Publisher first (who said it), then the document as a link: easy to scan. */}
          <ul className="mt-1.5 flex flex-col gap-1.5">
            {card.sources.map((s) => (
              <li key={`${s.title}-${s.publisher}`} className="text-xs leading-snug">
                {s.publisher && <span className="block font-semibold text-ink">{s.publisher}</span>}
                {s.url ? (
                  <a href={s.url} target="_blank" rel="noopener noreferrer" className="text-accent underline underline-offset-2 hover:text-brand-hover">
                    {s.title}
                    <ExternalLink aria-hidden="true" size={11} className="ml-1 inline align-baseline" />
                    <span className="sr-only"> (opens in a new tab)</span>
                  </a>
                ) : (
                  <span className="text-muted">{s.title}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </li>
  )
}

/**
 * AI advice (docs/api-contract-advice.md), used on the dashboard (GET /advice/today) and
 * the trip page (GET /trips/{id}/advice). Levels/scores come from the risk engine; only the
 * text may be AI-written. `source: "template"` shows a "Standard advice" label. The
 * disclaimer is always shown.
 *
 * Props: `query` (the useQuery result), `members` (for names; falls back to the relation
 * label), `title`, `loadingText`, and optionally `refresh` (a useRefreshAdvice mutation).
 */
export function AdviceCard({ query, members, title = "Today's advice", loadingText, refresh }) {
  const titleId = useId()
  const advice = query.data
  const refreshing = refresh?.isPending
  const refreshError = refresh?.error
  const nameOf = (card) => (members || []).find((m) => m.id === card.member_id)?.name || card.relation

  return (
    <section aria-labelledby={titleId} aria-busy={query.isLoading || refreshing || undefined} className="rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={titleId} className="flex flex-wrap items-center gap-2 text-h3 font-bold text-ink">
          <Sparkles aria-hidden="true" size={20} className="text-accent" />
          {title}
          {advice?.source === 'template' && (
            <span className="rounded-pill bg-subtle px-2.5 py-0.5 text-xs font-semibold text-muted ring-1 ring-line ring-inset">Standard advice</span>
          )}
          {advice?.source === 'ai' && (
            <span className="inline-flex items-center gap-1 rounded-pill bg-brand-soft px-2.5 py-0.5 text-xs font-semibold text-brand-hover">
              <ShieldCheck aria-hidden="true" size={13} />
              AI-written, safety-checked
            </span>
          )}
        </h2>
        {refresh && advice && (
          <button
            type="button"
            onClick={() => refresh.mutate()}
            disabled={refreshing}
            className="inline-flex min-h-11 items-center gap-1.5 rounded-pill px-4 text-sm font-semibold text-ink ring-1 ring-line hover:bg-subtle disabled:opacity-70"
          >
            <RefreshCw aria-hidden="true" size={15} className={cn(refreshing && 'animate-spin')} />
            {refreshing ? 'Refreshing…' : 'Refresh'}
          </button>
        )}
      </div>

      {refreshing && (
        <p role="status" className="mt-3 text-sm text-muted">
          Writing fresh advice for your family. This can take 10–20 seconds.
        </p>
      )}
      {refreshError && !refreshing && (
        <p role="alert" className="mt-3 flex items-start gap-2 rounded-control bg-risk-moderate p-3 text-sm text-risk-moderate-ink">
          <Info aria-hidden="true" size={16} className="mt-0.5 shrink-0" />
          {refreshError.status === 429 ? REFRESH_LIMIT_MESSAGE : refreshError.message}
        </p>
      )}

      {query.isLoading && (
        <div className="mt-4 flex flex-col gap-4">
          <div role="status" className="flex items-start gap-3 rounded-control bg-brand-soft p-4 text-sm text-brand-hover">
            <Spinner label="Loading advice" size={18} className="text-brand-hover" />
            <span>
              <span className="font-semibold">{loadingText || "Preparing today's advice…"}</span> The first time each day this
              can take 10–20 seconds.
            </span>
          </div>
          <Skeleton className="h-5 w-3/4" />
          <div className="grid gap-4 md:grid-cols-2">
            <Skeleton className="h-48" />
            <Skeleton className="h-48" />
          </div>
        </div>
      )}

      {query.isError && (
        <ErrorState className="mt-4" title="Advice didn't load" error={query.error} onRetry={() => query.refetch()} />
      )}

      {advice && (
        <div className={cn('mt-4 flex flex-col gap-4 transition-opacity', refreshing && 'opacity-60')}>
          <p className="text-lead text-ink">{advice.summary}</p>

          {advice.status === 'ready' && advice.members.length > 0 && (
            <ul className="grid gap-4 md:grid-cols-2">
              {advice.members.map((card) => (
                <MemberAdvice key={card.member_id} card={card} name={nameOf(card)} />
              ))}
            </ul>
          )}

          {advice.notes?.length > 0 && (
            <ul className="flex flex-col gap-1 text-sm text-muted">
              {advice.notes.map((note) => (
                <li key={note} className="flex items-start gap-2">
                  <Info aria-hidden="true" size={15} className="mt-0.5 shrink-0" /> {note}
                </li>
              ))}
            </ul>
          )}

          {/* A refresh keeps the id but clears feedback on the backend, so reset on generated_at too. */}
          {advice.id && <AdviceFeedback key={`${advice.id}-${advice.generated_at}`} adviceId={advice.id} />}
        </div>
      )}

      <p className="mt-4 flex items-start gap-2 border-t border-line pt-4 text-xs text-muted">
        <Info aria-hidden="true" size={14} className="mt-0.5 shrink-0" />
        {advice?.disclaimer || FALLBACK_DISCLAIMER}
      </p>
    </section>
  )
}
