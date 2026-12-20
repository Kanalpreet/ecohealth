import { Check, HeartPulse, Info, ListChecks, Luggage, TriangleAlert, UserRound } from 'lucide-react'
import { cn } from '../../lib/cn'
import { conditionLabel } from '../../lib/family'
import { factorLabel } from '../../lib/riskFormat'
import { becauseOf, personalKey, splitChecklist } from '../../lib/tripPacking'
import { RiskBadge } from '../ui/RiskBadge'

/*
 * Per-traveller view of the Trip Health Plan (GET /trips/{id}/plan). Everything comes from
 * the plan's structured fields; nothing is made up here:
 *   checklist_details[]: { item, category, reasons[], member_ids[] }  (member_ids [] = everyone)
 *   warning_details[]:   { code, severity, message, member_ids[], stop_position }
 *   travellers[]:        { member_id, level, score, top_factors[], worst_stop_position, stops[] }
 * plus each member's own profile (GET /members: age, conditions) and the trip advice's
 * per-traveller "why" (GET /trips/{id}/advice).
 */

function TickRow({ checked, onToggle, label, tag, tagTone = 'muted' }) {
  return (
    <li>
      <label className="flex min-h-11 cursor-pointer items-start gap-3 py-1.5 text-sm text-ink has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-focus">
        <input type="checkbox" className="sr-only" checked={checked} onChange={onToggle} />
        <span
          aria-hidden="true"
          className={cn(
            'mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-md ring-2 ring-inset',
            checked ? 'bg-brand text-white ring-brand' : 'ring-mint-strong',
          )}
        >
          {checked && <Check size={14} strokeWidth={3} />}
        </span>
        <span className="flex min-w-0 flex-col gap-1">
          <span className={checked ? 'text-muted line-through' : ''}>{label}</span>
          {tag && (
            <span
              className={cn(
                'self-start rounded-pill px-2 py-0.5 text-xs font-semibold',
                tagTone === 'condition' ? 'bg-danger-soft text-danger' : 'bg-subtle text-muted ring-1 ring-line ring-inset',
              )}
            >
              {tag}
            </span>
          )}
        </span>
      </label>
    </li>
  )
}

/** "Packing for everyone": items every traveller needs, each with the plan's reason. */
export function SharedPacking({ plan, ticks, toggle, personalCount }) {
  const { shared } = splitChecklist(plan)
  const done = shared.filter((d) => ticks[d.item]).length
  return (
    <section className="rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
      <h2 className="flex items-center gap-2 text-h3 font-bold text-ink">
        <ListChecks aria-hidden="true" size={20} className="text-accent" /> Packing for everyone
      </h2>
      {!shared.length ? (
        <p className="mt-4 text-sm text-muted">No shared packing items for this trip.</p>
      ) : (
        <>
          <p className="mt-1 text-sm text-muted">
            {done} of {shared.length} packed · saved on this device
          </p>
          <ul className="mt-2 flex flex-col divide-y divide-line">
            {shared.map((d) => (
              <TickRow
                key={d.item}
                checked={Boolean(ticks[d.item])}
                onToggle={() => toggle(d.item)}
                label={d.item}
                tag={d.reasons.length ? `for ${d.reasons.join('; ')}` : null}
              />
            ))}
          </ul>
        </>
      )}
      {personalCount > 0 && (
        <p className="mt-3 flex items-start gap-2 text-sm text-muted">
          <Info aria-hidden="true" size={15} className="mt-0.5 shrink-0" />
          Plus {personalCount} personal {personalCount === 1 ? 'item' : 'items'} for specific travellers, listed under their names below.
        </p>
      )}
    </section>
  )
}

function TravellerCard({ traveller, member, name, plan, adviceCard, ticks, toggle }) {
  const { personal } = splitChecklist(plan)
  const items = personal.filter((d) => d.member_ids.includes(traveller.member_id))
  const warnings = (plan.warning_details || []).filter((w) => w.member_ids?.includes(traveller.member_id))
  const conditions = (member?.conditions || []).filter((c) => c && c !== 'none').map(conditionLabel)
  const worstStop = plan.stops.find((s) => s.position === traveller.worst_stop_position)?.place
  const done = items.filter((d) => ticks[personalKey(d.item, traveller.member_id)]).length

  return (
    <li className="flex flex-col gap-4 rounded-card border border-line bg-surface p-5 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs font-bold tracking-wide text-accent uppercase">Personalised for</p>
          <h3 className="flex items-center gap-2 text-lg font-bold text-ink">
            <UserRound aria-hidden="true" size={18} className="shrink-0 text-muted" /> <span className="truncate">{name}</span>
          </h3>
        </div>
        <RiskBadge level={traveller.level} score={traveller.score} size="sm" />
      </div>

      {/* Who they are, as the risk engine sees them: age and approved conditions. */}
      <ul aria-label={`${name}'s profile`} className="flex flex-wrap gap-1.5">
        {typeof member?.age === 'number' && (
          <li className="rounded-pill bg-subtle px-2.5 py-0.5 text-xs font-semibold text-ink ring-1 ring-line ring-inset">Age {member.age}</li>
        )}
        {conditions.map((c) => (
          <li key={c} className="inline-flex items-center gap-1 rounded-pill bg-danger-soft px-2.5 py-0.5 text-xs font-semibold text-danger">
            <HeartPulse aria-hidden="true" size={12} /> {c}
          </li>
        ))}
        {!conditions.length && <li className="text-xs text-muted">No health conditions recorded</li>}
      </ul>

      {(worstStop || traveller.top_factors?.length > 0) && (
        <p className="text-sm text-ink">
          {worstStop && (
            <>
              Highest risk at <span className="font-semibold">{worstStop}</span>
            </>
          )}
          {traveller.top_factors?.length > 0 && (
            <span className="text-muted">
              {worstStop ? ' · ' : ''}main factors: {traveller.top_factors.map(factorLabel).join(', ')}
            </span>
          )}
        </p>
      )}

      {warnings.length > 0 && (
        <ul className="flex flex-col gap-2">
          {warnings.map((w) => (
            <li
              key={`${w.code}-${w.stop_position}-${w.message}`}
              className={cn(
                'flex items-start gap-2 rounded-control p-3 text-sm',
                w.severity === 'high' ? 'bg-danger-soft text-danger' : 'bg-risk-moderate text-risk-moderate-ink',
              )}
            >
              <TriangleAlert aria-hidden="true" size={16} className="mt-0.5 shrink-0" />
              <span className="font-semibold">{w.message}</span>
            </li>
          ))}
        </ul>
      )}

      <div>
        <h4 className="flex items-center gap-1.5 text-sm font-bold text-ink">
          <Luggage aria-hidden="true" size={15} className="text-accent" /> Extra for {name}
          {items.length > 0 && (
            <span className="font-normal text-muted">
              · {done} of {items.length} packed
            </span>
          )}
        </h4>
        {items.length ? (
          <ul className="mt-1 flex flex-col divide-y divide-line">
            {items.map((d) => {
              const key = personalKey(d.item, traveller.member_id)
              return (
                <TickRow
                  key={key}
                  checked={Boolean(ticks[key])}
                  onToggle={() => toggle(key)}
                  label={d.item}
                  tag={becauseOf(d, member, name)}
                  tagTone={d.category === 'condition' ? 'condition' : 'muted'}
                />
              )
            })}
          </ul>
        ) : (
          <p className="mt-1 text-sm text-muted">Nothing extra beyond the shared list.</p>
        )}
      </div>

      {adviceCard?.why && (
        <p className="border-l-2 border-line-strong/40 pl-3 text-sm text-ink">
          <span className="font-semibold">Why this matters for {name}: </span>
          {adviceCard.why}
        </p>
      )}
    </li>
  )
}

/** One card per traveller: profile, their own warnings, their own packing items, their "why". */
export function TravellerPersonalization({ plan, members, advice, ticks, toggle }) {
  const memberOf = (id) => (members || []).find((m) => m.id === id)
  return (
    <section aria-labelledby="personalised-title" className="flex flex-col gap-3">
      <div>
        <h2 id="personalised-title" className="text-h3 font-bold text-ink">
          Personalised for each traveller
        </h2>
        <p className="text-sm text-muted">
          Built from each person&apos;s age and health conditions by EcoHealth&apos;s fixed trip rules. Tick items off as you pack.
        </p>
      </div>
      <ul className="grid gap-4 md:grid-cols-2">
        {plan.travellers.map((t) => {
          const member = memberOf(t.member_id)
          return (
            <TravellerCard
              key={t.member_id}
              traveller={t}
              member={member}
              name={member?.name || t.name || 'Removed member'}
              plan={plan}
              adviceCard={advice?.members?.find((c) => c.member_id === t.member_id)}
              ticks={ticks}
              toggle={toggle}
            />
          )
        })}
      </ul>
    </section>
  )
}
