import { Link } from 'react-router'
import { ChevronDown, ExternalLink, Gauge, ListChecks, Network, TriangleAlert, Users } from 'lucide-react'
import { useNow } from '../../hooks/useRisk'
import { cn } from '../../lib/cn'
import { factorLabel, providerLabel, timeAgo } from '../../lib/riskFormat'

const EVIDENCE_TAG = {
  measured: { label: 'Measured', className: 'bg-success-soft text-success ring-success/25' },
  forecast: { label: 'Forecast', className: 'bg-info-soft text-info ring-info/25' },
  guidance: { label: 'Guidance', className: 'bg-[#f3e8ff] text-[#5b21b6] ring-[#5b21b6]/20' },
}

function SourceLink({ source }) {
  if (!source) return null
  const label = source.title || source.publisher || source.id
  return source.url ? (
    <a href={source.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-accent underline underline-offset-2 hover:text-brand-hover">
      {label}
      <ExternalLink aria-hidden="true" size={11} />
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  ) : (
    <span>{label}</span>
  )
}

function Block({ icon: Icon, title, children }) {
  return (
    <div>
      <h4 className="flex items-center gap-1.5 text-sm font-bold text-ink">
        <Icon aria-hidden="true" size={15} className="text-accent" /> {title}
      </h4>
      <div className="mt-1.5">{children}</div>
    </div>
  )
}

/** data_freshness may be a list or a provider map; shown as "Air quality: live, 5 min ago". */
function freshnessRows(freshness, now) {
  if (!freshness) return []
  const entries = Array.isArray(freshness) ? freshness.map((f) => [f.provider || f.name || f.source, f]) : Object.entries(freshness)
  return entries.map(([name, f]) => {
    const state = typeof f === 'string' ? f : f?.source || f?.status
    const when = typeof f === 'object' && (f.fetched_at || f.as_of)
    return `${providerLabel(name)}: ${[state, when && timeAgo(when, now)].filter(Boolean).join(', ')}`
  })
}

/**
 * "How EcoHealth decided" (expandable, native <details>): the measurements used (with source and
 * age), each member's risk factors, the evidence behind the advice tagged Measured / Forecast /
 * Guidance with source links, uncertainty notes and a link to the full agent run.
 * Renders nothing when the advice has no `explanation`.
 */
export function DecisionDetails({ explanation, runId, members }) {
  const now = useNow(60_000)
  if (!explanation) return null
  const sources = explanation.sources || []
  const sourceById = (id) => sources.find((s) => s.id === id) || { id }
  const nameOf = (id) => (members || []).find((m) => m.id === id)?.name || 'Family member'
  const freshness = freshnessRows(explanation.data_freshness, now)

  return (
    <details className="group rounded-card bg-subtle ring-1 ring-line ring-inset">
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 px-4 py-2 text-sm font-bold text-ink [&::-webkit-details-marker]:hidden">
        How EcoHealth decided
        <ChevronDown aria-hidden="true" size={16} className="text-muted transition-transform group-open:rotate-180" />
      </summary>
      <div className="flex flex-col gap-4 border-t border-line px-4 py-4">
        {explanation.measurements?.length > 0 && (
          <Block icon={Gauge} title="Measurements">
            <ul className="flex flex-col gap-1 text-sm text-ink">
              {explanation.measurements.map((m, i) => (
                <li key={`${m.metric}-${i}`}>
                  <span className="font-semibold">{factorLabel(m.metric)}:</span>{' '}
                  <span className="tabular-nums">
                    {m.value ?? 'Not available'}
                    {m.value != null && m.unit ? ` ${m.unit}` : ''}
                  </span>
                  <span className="text-muted">
                    {m.source && ` · ${providerLabel(m.source)}`}
                    {m.as_of && ` · updated ${timeAgo(m.as_of, now)}`}
                  </span>
                </li>
              ))}
            </ul>
            {freshness.length > 0 && <p className="mt-1 text-xs text-muted">Data freshness: {freshness.join(' · ')}</p>}
          </Block>
        )}

        {explanation.member_factors?.length > 0 && (
          <Block icon={Users} title="Each person's risk factors">
            <ul className="flex flex-col gap-1 text-sm text-ink">
              {explanation.member_factors.map((mf) => (
                <li key={mf.member_id}>
                  <span className="font-semibold">{nameOf(mf.member_id)}:</span>{' '}
                  {(mf.factors || []).map((f) => (typeof f === 'string' ? factorLabel(f) : f.label || factorLabel(f.factor))).join(', ') || 'none'}
                </li>
              ))}
            </ul>
          </Block>
        )}

        {explanation.evidence?.length > 0 && (
          <Block icon={ListChecks} title="Evidence">
            <ul className="flex flex-col gap-2 text-sm text-ink">
              {explanation.evidence.map((ev, i) => {
                const tag = EVIDENCE_TAG[ev.kind]
                return (
                  <li key={i} className="flex flex-col gap-1">
                    <span className="flex flex-wrap items-start gap-2">
                      {tag && <span className={cn('rounded-pill px-2 py-0.5 text-xs font-semibold ring-1 ring-inset', tag.className)}>{tag.label}</span>}
                      <span className="min-w-0 flex-1">{ev.claim}</span>
                    </span>
                    {ev.source_ids?.length > 0 && (
                      <span className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted">
                        {ev.source_ids.map((id) => (
                          <SourceLink key={id} source={sourceById(id)} />
                        ))}
                      </span>
                    )}
                  </li>
                )
              })}
            </ul>
          </Block>
        )}

        {explanation.uncertainty?.length > 0 && (
          <Block icon={TriangleAlert} title="What we're less sure about">
            <ul className="flex list-disc flex-col gap-1 pl-5 text-sm text-muted">
              {explanation.uncertainty.map((u) => (
                <li key={u}>{u}</li>
              ))}
            </ul>
          </Block>
        )}

        {runId && (
          <Link to={`/ai-activity/${runId}`} className="inline-flex min-h-11 items-center gap-1.5 self-start text-sm font-semibold text-accent underline-offset-4 hover:underline">
            <Network aria-hidden="true" size={15} /> See every step the agents took
          </Link>
        )}
      </div>
    </details>
  )
}
