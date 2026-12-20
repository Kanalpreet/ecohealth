import { cn } from '../../lib/cn'
import { RISK_LEVELS } from '../../lib/risk'

/**
 * Key for a PERSON's risk levels: icon + name + score range, in the same colours as
 * RiskBadge, so people can read "58 · High" without knowing the scale.
 * Ranges come from `min` in lib/risk.js (LEVELS in risk_config.py).
 */
export function RiskLegend({ className, title = 'Risk levels (score out of 100)' }) {
  return (
    <div className={cn('flex flex-col gap-2', className)}>
      <p className="text-xs font-semibold text-muted">{title}</p>
      <ul className="flex flex-wrap gap-1.5">
        {RISK_LEVELS.map((level, i) => {
          const next = RISK_LEVELS[i + 1]
          const range = next ? `${level.min}–${next.min - 1}` : `${level.min}+`
          const Icon = level.icon
          return (
            <li
              key={level.name}
              className={cn('inline-flex items-center gap-1 rounded-pill px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ring-1 ring-inset', level.className)}
            >
              <Icon aria-hidden="true" size={13} />
              {level.name}
              <span className="font-normal tabular-nums opacity-80">{range}</span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
