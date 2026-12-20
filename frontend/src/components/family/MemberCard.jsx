import { Clock, Pencil } from 'lucide-react'
import { conditionLabel, formatDays, formatTime, initialOf, nearestSensitivity, relationLabel, sensitivityLabel } from '../../lib/family'
import { Skeleton } from '../ui/Skeleton'

/** One family member: avatar, name, age, "You" badge or relation, conditions, routines, Edit. */
export function MemberCard({ member, routinesQuery, onEdit, onAddRoutine = onEdit }) {
  const routines = routinesQuery?.data || []
  const sensitivity = nearestSensitivity(member.sensitivity)
  return (
    <article className="flex h-full flex-col gap-4 rounded-card border border-line bg-surface p-5 shadow-card">
      <div className="flex items-start gap-3">
        <span aria-hidden="true" className="flex size-12 shrink-0 items-center justify-center rounded-full bg-brand-soft text-lg font-extrabold text-brand-hover">
          {initialOf(member.name)}
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="flex flex-wrap items-center gap-2 text-lg font-bold text-ink">
            <span className="truncate">
              {member.name}, <span className="font-semibold">{member.age}</span>
            </span>
            {member.is_self ? (
              <span className="rounded-pill bg-brand px-2.5 py-0.5 text-xs font-semibold text-white">You</span>
            ) : (
              relationLabel(member.relation) && <span className="rounded-pill bg-subtle px-2.5 py-0.5 text-xs font-semibold text-muted ring-1 ring-line ring-inset">{relationLabel(member.relation)}</span>
            )}
          </h3>
          <p className="text-sm text-muted">
            {member.conditions.length ? member.conditions.map(conditionLabel).join(' · ') : 'No known conditions'}
            {sensitivity !== 1 && <> · Sensitivity: {sensitivityLabel(member.sensitivity)}</>}
          </p>
        </div>
        <button
          type="button"
          onClick={onEdit}
          className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-control px-3 text-sm font-semibold text-ink ring-1 ring-line hover:bg-subtle"
        >
          <Pencil aria-hidden="true" size={15} />
          Edit<span className="sr-only"> {member.name}</span>
        </button>
      </div>

      <div className="border-t border-line pt-3">
        <p className="text-xs font-semibold tracking-wide text-muted uppercase">Routines{routinesQuery?.isSuccess ? ` (${routines.length})` : ''}</p>
        {routinesQuery?.isLoading ? (
          <Skeleton className="mt-2 h-8 w-2/3" />
        ) : routinesQuery?.isError ? (
          <p className="mt-2 text-sm text-danger">Routines didn't load.</p>
        ) : routines.length === 0 ? (
          <p className="mt-2 text-sm text-muted">
            No routines yet.{' '}
            <button type="button" onClick={onAddRoutine} className="font-semibold text-accent underline-offset-4 hover:underline">
              Add one<span className="sr-only"> for {member.name}</span>
            </button>{' '}
            to check a regular walk or commute against the forecast.
          </p>
        ) : (
          <ul className="mt-2 flex flex-wrap gap-2">
            {routines.map((r) => (
              <li key={r.id} className="inline-flex items-center gap-1.5 rounded-pill bg-subtle px-3 py-1 text-xs font-semibold text-ink ring-1 ring-line ring-inset">
                <Clock aria-hidden="true" size={12} className="text-accent" />
                {r.activity} · {formatTime(r.start_time)} · {formatDays(r.days_of_week)}
              </li>
            ))}
          </ul>
        )}
      </div>
    </article>
  )
}
