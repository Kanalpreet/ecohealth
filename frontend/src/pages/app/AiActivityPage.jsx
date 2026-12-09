import { Link, useParams } from 'react-router'
import { ArrowLeft, ArrowRight, Bot, CircleCheck, CircleX, Clock, Coins, Info, Network, TriangleAlert } from 'lucide-react'
import { AgentIcon, AgentTimeline } from '../../components/agent/AgentTimeline'
import { EmptyState } from '../../components/ui/EmptyState'
import { ErrorState } from '../../components/ui/ErrorState'
import { Skeleton } from '../../components/ui/Skeleton'
import { useAgentRunDetail, useAgentRuns } from '../../hooks/useAgent'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { useNow } from '../../hooks/useRisk'
import { agentMeta, agentsIn, formatDuration, planText, runKindLabel } from '../../lib/agents'
import { cn } from '../../lib/cn'
import { timeAgo } from '../../lib/riskFormat'

const STATUS = {
  done: { label: 'Done', icon: CircleCheck, className: 'bg-success-soft text-success' },
  fallback: { label: 'Standard advice', icon: Info, className: 'bg-subtle text-muted' },
  failed: { label: 'Failed', icon: CircleX, className: 'bg-danger-soft text-danger' },
  running: { label: 'Running', icon: Clock, className: 'bg-info-soft text-info' },
}

function StatusPill({ status }) {
  const s = STATUS[status] || { label: status || 'Unknown', icon: Info, className: 'bg-subtle text-muted' }
  const Icon = s.icon
  return (
    <span className={cn('inline-flex items-center gap-1 rounded-pill px-2.5 py-0.5 text-xs font-semibold', s.className)}>
      <Icon aria-hidden="true" size={13} /> {s.label}
    </span>
  )
}

function runAgents(run) {
  const list = Array.isArray(run.agents_used) ? run.agents_used : agentsIn(run.events)
  return list
}

function runDurationMs(run) {
  const a = Date.parse(run.started_at)
  const b = Date.parse(run.finished_at)
  return Number.isNaN(a) || Number.isNaN(b) ? null : b - a
}

function Unavailable({ error }) {
  if (error?.status === 404 || error?.status === 501) {
    return <p className="rounded-card bg-subtle p-4 text-sm text-muted ring-1 ring-line ring-inset">AI activity isn&apos;t available yet. Please check back later.</p>
  }
  return null
}

/** /ai-activity: the latest agent runs (kind, status, agents used, time, tokens). */
export function AiActivityPage() {
  useDocumentTitle('AI Activity')
  const now = useNow(60_000)
  const runs = useAgentRuns(20)
  const list = Array.isArray(runs.data) ? runs.data : runs.data?.items || []
  const missing = runs.error?.status === 404 || runs.error?.status === 501

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-h1 font-extrabold text-brand-hover">AI Activity</h1>
        <p className="mt-1 text-muted">Every time EcoHealth&apos;s AI agents prepare advice, the steps they took are recorded here.</p>
      </div>

      {runs.isLoading && <Skeleton className="h-48 w-full" />}
      {missing && <Unavailable error={runs.error} />}
      {runs.isError && !missing && <ErrorState title="AI activity didn't load" error={runs.error} onRetry={() => runs.refetch()} />}
      {runs.isSuccess && list.length === 0 && (
        <EmptyState icon={Bot} title="No AI runs yet" description="Runs appear here when advice is prepared for your family or a trip." />
      )}

      {list.length > 0 && (
        <ul className="flex flex-col gap-3">
          {list.map((run) => {
            const agents = runAgents(run)
            const ms = runDurationMs(run)
            return (
              <li key={run.id}>
                <Link
                  to={`/ai-activity/${run.id}`}
                  className="flex flex-col gap-3 rounded-card border border-line bg-surface p-4 shadow-card transition-shadow hover:shadow-raised sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-center gap-2 font-bold text-ink">
                      {runKindLabel(run.kind)} <StatusPill status={run.status} />
                    </p>
                    <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
                      <span>{timeAgo(run.started_at, now)}</span>
                      {ms != null && <span>took {formatDuration(ms)}</span>}
                      {typeof run.tokens_total === 'number' && (
                        <span className="inline-flex items-center gap-1">
                          <Coins aria-hidden="true" size={13} /> {run.tokens_total.toLocaleString('en-US')} tokens
                        </span>
                      )}
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="flex -space-x-1.5" aria-label={`Agents: ${agents.map((a) => agentMeta(a).label).join(', ') || 'none'}`}>
                      {agents.map((a) => (
                        <AgentIcon key={a} agent={a} size={14} className="size-7 ring-2 ring-surface" />
                      ))}
                    </span>
                    <span className="text-sm font-semibold text-muted">{agents.length} agents</span>
                    <ArrowRight aria-hidden="true" size={16} className="text-accent" />
                  </div>
                </Link>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

/** /ai-activity/:runId: one run's plan and full event timeline. */
export function AiRunPage() {
  const { runId } = useParams()
  useDocumentTitle('AI run')
  const now = useNow(60_000)
  const run = useAgentRunDetail(runId)
  const r = run.data
  const missing = run.error?.status === 404 || run.error?.status === 501
  const events = r?.events || []
  const plan = r ? planText(r.plan, events) : null
  const agents = r ? runAgents(r) : []
  const ms = r ? runDurationMs(r) : null

  return (
    <div className="flex flex-col gap-6">
      <Link to="/ai-activity" className="inline-flex min-h-11 items-center gap-1.5 self-start font-semibold text-accent underline-offset-4 hover:underline">
        <ArrowLeft aria-hidden="true" size={16} /> AI Activity
      </Link>

      {run.isLoading && <Skeleton className="h-64 w-full" />}
      {missing && <p className="rounded-card bg-subtle p-4 text-sm text-muted ring-1 ring-line ring-inset">This run isn&apos;t available. It may not exist, or AI activity isn&apos;t available yet.</p>}
      {run.isError && !missing && <ErrorState title="This run didn't load" error={run.error} onRetry={() => run.refetch()} />}

      {r && (
        <>
          <div>
            <h1 className="flex flex-wrap items-center gap-3 text-h1 font-extrabold text-brand-hover">
              {runKindLabel(r.kind)} <StatusPill status={r.status} />
            </h1>
            <p className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-muted">
              <span>Started {timeAgo(r.started_at, now)}</span>
              {ms != null && <span>Took {formatDuration(ms)}</span>}
              <span>{agents.length} agents</span>
              {typeof r.tokens_total === 'number' && <span>{r.tokens_total.toLocaleString('en-US')} tokens</span>}
            </p>
          </div>

          {plan && (
            <section aria-labelledby="plan-title" className="rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
              <h2 id="plan-title" className="flex items-center gap-2 text-h3 font-bold text-ink">
                <Network aria-hidden="true" size={20} className="text-accent" /> Supervisor&apos;s plan
              </h2>
              <p className="mt-2 text-ink">{plan}</p>
            </section>
          )}

          <section aria-labelledby="steps-title" className="rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
            <h2 id="steps-title" className="flex items-center gap-2 text-h3 font-bold text-ink">
              <Bot aria-hidden="true" size={20} className="text-accent" /> Every step ({events.length})
            </h2>
            <div className="mt-4">
              {events.length ? <AgentTimeline events={events} /> : <p className="text-sm text-muted">No steps were recorded for this run.</p>}
            </div>
            {r.status === 'failed' && (
              <p className="mt-4 flex items-start gap-2 text-sm text-danger">
                <TriangleAlert aria-hidden="true" size={16} className="mt-0.5 shrink-0" /> This run failed; standard advice was shown instead.
              </p>
            )}
          </section>
        </>
      )}
    </div>
  )
}
