import { CircleCheck, CloudSun, Info } from 'lucide-react'
import { useClimateProfile } from '../../hooks/useFamily'
import { cn } from '../../lib/cn'
import { factorLabel } from '../../lib/riskFormat'
import { Skeleton } from '../ui/Skeleton'

// Strength chips: text + a filled dot count, so the meaning never relies on colour alone.
const STRENGTH = {
  low: { label: 'Low', dots: 1, className: 'bg-subtle text-ink ring-line-strong/40' },
  medium: { label: 'Medium', dots: 2, className: 'bg-risk-moderate text-risk-moderate-ink ring-risk-moderate-ink/20' },
  high: { label: 'High', dots: 3, className: 'bg-risk-high text-risk-high-ink ring-risk-high-ink/20' },
}

function FactorChip({ factor }) {
  const s = STRENGTH[factor.strength] || STRENGTH.low
  return (
    <li title={factor.note || undefined} className={cn('inline-flex items-center gap-1.5 rounded-pill px-3 py-1 text-xs font-semibold ring-1 ring-inset', s.className)}>
      <span aria-hidden="true" className="flex gap-0.5">
        {[1, 2, 3].map((n) => (
          <span key={n} className={cn('size-1.5 rounded-full', n <= s.dots ? 'bg-current' : 'bg-current/25')} />
        ))}
      </span>
      {factorLabel(factor.factor)}: {s.label}
      {factor.note && <span className="sr-only"> ({factor.note})</span>}
    </li>
  )
}

/**
 * "Climate profile" for one member (GET /members/{id}/climate-profile): each condition with
 * the climate factors that affect it as low/medium/high chips, the conditions that are not
 * climate-related, and the disclaimer. A missing endpoint shows a short friendly note.
 */
export function ClimateProfileCard({ memberId }) {
  const profile = useClimateProfile(memberId)
  const p = profile.data

  return (
    <section aria-labelledby="climate-profile-title" className="rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
      <h2 id="climate-profile-title" className="flex items-center gap-2 text-h3 font-bold text-ink">
        <CloudSun aria-hidden="true" size={20} className="text-accent" />
        Climate profile
      </h2>

      {profile.isLoading && <Skeleton className="mt-4 h-24 w-full" />}
      {profile.isError && <p className="mt-3 text-sm text-muted">The climate profile isn't available right now. Please try again later.</p>}

      {p && (
        <div className="mt-4 flex flex-col gap-4">
          {p.conditions.length === 0 ? (
            <p className="text-sm text-muted">No climate-sensitive conditions recorded. Age still shapes how weather and air affect them.</p>
          ) : (
            <ul className="flex flex-col gap-3">
              {p.conditions.map((c) => (
                <li key={c.code} className="rounded-card bg-subtle p-4 ring-1 ring-line ring-inset">
                  <p className="font-semibold text-ink">{c.label}</p>
                  {c.factors.length ? (
                    <ul aria-label={`Climate factors for ${c.label}`} className="mt-2 flex flex-wrap gap-2">
                      {c.factors.map((f) => (
                        <FactorChip key={f.factor} factor={f} />
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-sm text-muted">No climate factors listed.</p>
                  )}
                </li>
              ))}
            </ul>
          )}

          {p.not_climate_related?.length > 0 && (
            <div>
              <h3 className="text-sm font-bold text-ink">Not affected by climate</h3>
              <ul className="mt-1.5 flex flex-col gap-1 text-sm text-muted">
                {p.not_climate_related.map((text) => (
                  <li key={text} className="flex items-start gap-2">
                    <CircleCheck aria-hidden="true" size={15} className="mt-0.5 shrink-0" /> {text}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {p.disclaimer && (
            <p className="flex items-start gap-2 border-t border-line pt-3 text-xs text-muted">
              <Info aria-hidden="true" size={14} className="mt-0.5 shrink-0" /> {p.disclaimer}
            </p>
          )}
        </div>
      )}
    </section>
  )
}
