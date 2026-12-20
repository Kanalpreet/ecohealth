import { useId } from 'react'
import { motion } from 'motion/react'
import {
  BookOpen, CalendarClock, Calculator, Check, CloudSun, LoaderCircle, PenLine, Plane, ShieldCheck, TriangleAlert, Workflow,
} from 'lucide-react'
import { useMotionSafe } from '../../hooks/useMotionSafe'
import { useRunStream } from '../../hooks/useRunStream'
import { agentInfo, agentsInOrder, buildSteps, RUN_OUTCOME } from '../../lib/agentSteps'
import { cn } from '../../lib/cn'

const ICONS = {
  supervisor: Workflow,
  environment: CloudSun,
  activity_planner: CalendarClock,
  research: BookOpen,
  travel: Plane,
  writer: PenLine,
  assistant: PenLine,
  verifier: ShieldCheck,
  system: Calculator,
}

function AgentIcon({ agent, size = 15, className }) {
  const Icon = ICONS[agent] || Workflow
  return <Icon aria-hidden="true" size={size} className={className} />
}

/** The agents that took part, in order; the one working right now is highlighted. */
function TeamStrip({ agents, active }) {
  if (!agents.length) return null
  return (
    <ul aria-label="AI agents in this run" className="flex flex-wrap gap-1.5">
      {agents.map((id) => {
        const info = agentInfo(id)
        const isActive = id === active
        return (
          <li
            key={id}
            title={info.role}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-pill px-2.5 py-1 text-xs font-semibold ring-1 ring-inset transition-colors',
              isActive ? 'bg-brand text-white ring-brand' : 'bg-surface text-ink ring-line',
            )}
          >
            <AgentIcon agent={id} size={13} className={cn(isActive && 'motion-safe:animate-pulse')} />
            {info.name}
            {isActive && <span className="sr-only"> (working now)</span>}
          </li>
        )
      })}
    </ul>
  )
}

function StatusIcon({ status }) {
  if (status === 'running') return <LoaderCircle aria-label="In progress" size={16} className="shrink-0 animate-spin text-accent" />
  if (status === 'error') return <TriangleAlert aria-label="Problem" size={16} className="shrink-0 text-risk-high-ink" />
  return <Check aria-label="Done" size={16} strokeWidth={3} className="shrink-0 text-success" />
}

function Step({ step }) {
  const enter = useMotionSafe({ initial: { opacity: 0, y: 6 }, animate: { opacity: 1, y: 0 }, transition: { duration: 0.25 } })
  const info = agentInfo(step.agent)
  return (
    <motion.li {...enter} className="relative flex gap-3 pb-3 last:pb-0">
      <span
        aria-hidden="true"
        className={cn(
          'z-10 flex size-7 shrink-0 items-center justify-center rounded-full ring-2 ring-surface',
          step.agent === 'verifier' ? 'bg-success-soft text-success' : step.agent === 'system' ? 'bg-subtle text-ink' : 'bg-brand-soft text-brand-hover',
        )}
      >
        <AgentIcon agent={step.agent} size={14} />
      </span>
      <div className="min-w-0 flex-1 pt-0.5">
        <p className="flex items-start justify-between gap-2">
          <span className={cn('text-sm font-semibold', step.status === 'error' ? 'text-risk-high-ink' : 'text-ink')}>
            {step.headline}
            {step.status === 'running' && '…'}
          </span>
          <StatusIcon status={step.status} />
        </p>
        {/* Drafts and reports can be long: 3 lines, the full text on hover / for screen readers. */}
        <p className="line-clamp-3 text-xs text-muted" title={step.detail || undefined}>
          <span className="font-semibold">{info.name}</span>
          {step.detail && step.detail !== step.headline && <> · <span className="break-words">{step.detail}</span></>}
        </p>
      </div>
    </motion.li>
  )
}

/**
 * Real agent activity for one run (GET /agent/runs/{id}/stream), in plain language.
 * While the run is going it reads "AI is working…" with the agent at work highlighted;
 * for a finished run it replays the steps ("How this answer was made").
 *
 * Props: runId, onDone(outcome)?, title?, className?
 */
export function AgentActivity({ runId, onDone, title, className }) {
  const titleId = useId()
  const { events, phase, outcome, error } = useRunStream(runId, { onDone })
  const steps = buildSteps(events)
  const working = phase === 'streaming'
  const last = events[events.length - 1]
  const active = working ? last?.agent || 'supervisor' : null
  const waiting = working && !steps.some((s) => s.status === 'running')

  return (
    <section
      aria-labelledby={titleId}
      aria-busy={working || undefined}
      className={cn('rounded-card bg-subtle p-4 ring-1 ring-line ring-inset', className)}
    >
      <h3 id={titleId} className="flex items-center gap-2 text-sm font-bold text-ink">
        {working ? (
          <LoaderCircle aria-hidden="true" size={16} className="animate-spin text-accent" />
        ) : (
          <Workflow aria-hidden="true" size={16} className="text-accent" />
        )}
        {title || (working ? 'AI is working on it…' : 'How this was made')}
      </h3>
      <p className="mt-0.5 text-xs text-muted">
        Real steps from EcoHealth&apos;s AI agents. Scores always come from the risk engine (fixed rules), never from the AI.
      </p>

      <div className="mt-3">
        <TeamStrip agents={agentsInOrder(events)} active={active} />
      </div>

      {/* Polite live region: screen readers hear each new step once. */}
      <ol aria-live="polite" className="relative mt-3 flex flex-col before:absolute before:top-2 before:bottom-2 before:left-3.5 before:w-px before:bg-line">
        {steps.map((step) => (
          <Step key={step.key} step={step} />
        ))}
        {waiting && (
          <li className="relative flex items-center gap-3">
            <span aria-hidden="true" className="z-10 flex size-7 shrink-0 items-center justify-center rounded-full bg-surface ring-2 ring-surface">
              <LoaderCircle size={14} className="animate-spin text-accent" />
            </span>
            <span className="text-sm text-muted">
              {steps.length ? `${agentInfo(active).name} is thinking…` : 'Starting the agents…'}
            </span>
          </li>
        )}
      </ol>

      {phase === 'done' && outcome && (
        <p className={cn('mt-3 flex items-start gap-2 text-xs font-semibold', outcome === 'done' ? 'text-success' : 'text-muted')}>
          {outcome === 'done' ? <ShieldCheck aria-hidden="true" size={14} className="mt-px shrink-0" /> : null}
          {RUN_OUTCOME[outcome] || null}
        </p>
      )}
      {phase === 'done' && !steps.length && (
        <p className="mt-2 text-xs text-muted">No steps were recorded for this run (steps are kept for 30 days).</p>
      )}
      {phase === 'error' && (
        <p role="alert" className="mt-3 text-xs text-risk-high-ink">
          Couldn&apos;t load the live steps ({error?.message || 'connection lost'}).
        </p>
      )}
    </section>
  )
}
