import { cn } from '../../lib/cn'
import { agentMeta, EVENT_LABELS, formatDuration } from '../../lib/agents'

/** Agent icon in its colour (decorative; the agent's name is always written next to it). */
export function AgentIcon({ agent, size = 16, className }) {
  const meta = agentMeta(agent)
  const Icon = meta.icon
  return (
    <span aria-hidden="true" className={cn('flex size-8 shrink-0 items-center justify-center rounded-pill', meta.className, className)}>
      <Icon size={size} />
    </span>
  )
}

/**
 * One row per trace event: agent icon + name, event type, title, detail and duration.
 * Reviews and revisions are highlighted (amber), errors in red. `live` announces new rows.
 */
export function AgentTimeline({ events = [], live = false }) {
  if (!events.length) return null
  return (
    <ol aria-live={live ? 'polite' : undefined} className="flex flex-col gap-2">
      {events.map((e, i) => {
        const meta = agentMeta(e.agent)
        const highlight = e.type === 'review' || e.type === 'revise'
        const failed = e.type === 'error'
        return (
          <li
            key={e.seq ?? i}
            className={cn(
              'flex items-start gap-3 rounded-control p-2.5',
              highlight && 'bg-risk-moderate/60 ring-1 ring-risk-moderate-ink/20 ring-inset',
              failed && 'bg-danger-soft ring-1 ring-danger/25 ring-inset',
            )}
          >
            <AgentIcon agent={e.agent} />
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
                <span className="font-bold text-ink">{meta.label}</span>
                <span className={cn('text-xs font-semibold', highlight ? 'text-risk-moderate-ink' : failed ? 'text-danger' : 'text-muted')}>
                  {EVENT_LABELS[e.type] || e.type}
                </span>
                {typeof e.duration_ms === 'number' && <span className="ml-auto text-xs text-muted tabular-nums">{formatDuration(e.duration_ms)}</span>}
              </p>
              {e.title && <p className="text-sm text-ink">{e.title}</p>}
              {e.detail && typeof e.detail === 'string' && <p className="mt-0.5 text-xs break-words text-muted">{e.detail}</p>}
            </div>
          </li>
        )
      })}
    </ol>
  )
}
