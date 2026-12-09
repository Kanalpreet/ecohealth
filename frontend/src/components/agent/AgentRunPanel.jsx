import { useState } from 'react'
import { Link } from 'react-router'
import { ChevronDown, Info, Network } from 'lucide-react'
import { agentMeta, agentsIn, EVENT_LABELS, eventsSpanMs, formatDuration, planText } from '../../lib/agents'
import { cn } from '../../lib/cn'
import { Spinner } from '../ui/Spinner'
import { AgentIcon, AgentTimeline } from './AgentTimeline'

/**
 * Live view of an agent run (from useAgentRun): the Supervisor's plan at the top and one row per
 * real trace event as it streams in. When the run is done it collapses to
 * "Made by 5 agents in 14 s · View steps". Nothing here is simulated.
 */
export function AgentRunPanel({ run, compact = false }) {
  const [open, setOpen] = useState(false)
  if (!run) return null

  const live = run.status === 'starting' || run.status === 'streaming'
  const events = run.events || []
  const agents = agentsIn(events)

  // Compact (chat): one line with the agents working so far and the latest real step.
  if (compact) {
    if (!live) return null
    const last = events[events.length - 1]
    return (
      <div role="status" className="flex flex-wrap items-center gap-2 rounded-control bg-subtle px-3 py-2 text-sm ring-1 ring-line ring-inset">
        <Spinner label="Agents working" size={14} />
        <span className="flex -space-x-1.5" aria-hidden="true">
          {agents.map((a) => (
            <AgentIcon key={a} agent={a} size={12} className="size-6 ring-2 ring-subtle" />
          ))}
        </span>
        <span className="min-w-0 flex-1 truncate text-muted">
          {last ? `${agentMeta(last.agent).label}: ${last.title || EVENT_LABELS[last.type] || last.type}` : 'Starting…'}
        </span>
        {agents.length > 0 && <span className="sr-only">Agents so far: {agents.map((a) => agentMeta(a).label).join(', ')}</span>}
      </div>
    )
  }
  const plan = planText(null, events)
  const spanMs = eventsSpanMs(events) ?? (run.finishedAt && run.startedAt ? run.finishedAt - run.startedAt : null)
  const stepsLink = run.runId ? `/ai-activity/${run.runId}` : null

  if (!live && run.status !== 'error') {
    return (
      <div className="rounded-control bg-subtle px-3 py-2 text-sm ring-1 ring-line ring-inset">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <Network aria-hidden="true" size={15} className="text-accent" />
          {run.cached ? (
            <span className="text-ink">Saved advice from today&apos;s agent run</span>
          ) : (
            <span className="text-ink">
              Made by {agents.length} agent{agents.length === 1 ? '' : 's'}
              {spanMs != null && ` in ${formatDuration(spanMs)}`}
              {run.result === 'fallback' && ' · standard advice used'}
              {run.result === 'failed' && ' · the run failed, standard advice shown'}
            </span>
          )}
          {events.length > 0 && (
            <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="inline-flex min-h-9 items-center gap-1 font-semibold text-accent hover:underline">
              · {open ? 'Hide steps' : 'View steps'}
              <ChevronDown aria-hidden="true" size={14} className={cn('transition-transform', open && 'rotate-180')} />
            </button>
          )}
          {!events.length && stepsLink && (
            <Link to={stepsLink} className="font-semibold text-accent underline-offset-4 hover:underline">
              · View steps
            </Link>
          )}
        </div>
        {open && (
          <div className="mt-3 flex flex-col gap-3">
            {plan && <p className="text-sm text-ink"><span className="font-semibold">Plan: </span>{plan}</p>}
            <AgentTimeline events={events} />
            {stepsLink && (
              <Link to={stepsLink} className="self-start text-sm font-semibold text-accent underline-offset-4 hover:underline">
                Open in AI Activity
              </Link>
            )}
          </div>
        )}
      </div>
    )
  }

  return (
    <section aria-label="Agents at work" className="rounded-card bg-subtle p-4 ring-1 ring-line ring-inset">
      <p className="flex items-center gap-2 text-sm font-bold text-ink">
        {live ? <Spinner label="Agents working" size={16} /> : <Info aria-hidden="true" size={16} className="text-danger" />}
        {live ? 'Agents at work' : "The live steps couldn't be shown"}
        {live && agents.length > 0 && <span className="font-normal text-muted">· {agents.length} so far</span>}
      </p>
      {run.status === 'error' && <p className="mt-1 text-sm text-muted">{run.error?.message || 'Please try again.'}</p>}
      {plan && (
        <p className="mt-3 rounded-control bg-surface p-3 text-sm text-ink ring-1 ring-line ring-inset">
          <span className="font-semibold">Supervisor&apos;s plan: </span>
          {plan}
        </p>
      )}
      {live && events.length === 0 && <p className="mt-2 text-sm text-muted">Starting the run…</p>}
      <div className="mt-3">
        <AgentTimeline events={events.filter((e) => e.type !== 'plan' || !plan)} live />
      </div>
    </section>
  )
}
