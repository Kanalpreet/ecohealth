import { useId } from 'react'
import { cn } from '../../lib/cn'
import { controlClasses, describedBy } from '../../lib/field'
import { FieldMessages } from './Field'

/** Labelled <textarea> with an optional live character count (`maxLength` + `count`). */
export function Textarea({ label, hint, error, count, maxLength, rows = 3, className, id, ref, ...props }) {
  const autoId = useId()
  const fieldId = id || autoId
  const hintId = `${fieldId}-hint`
  const errorId = `${fieldId}-error`
  return (
    <div className={cn('flex flex-col gap-1.5', className)}>
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={fieldId} className="text-sm font-semibold text-ink">
          {label}
        </label>
        {maxLength && typeof count === 'number' && (
          <span className={cn('text-xs tabular-nums', count > maxLength ? 'text-danger' : 'text-muted')} aria-live="polite">
            {count}/{maxLength}
          </span>
        )}
      </div>
      <textarea
        ref={ref}
        id={fieldId}
        rows={rows}
        maxLength={maxLength}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy({ hint, error, hintId, errorId })}
        className={cn(controlClasses, 'resize-y', error ? 'border-danger' : 'border-line-strong')}
        {...props}
      />
      <FieldMessages hint={hint} error={error} hintId={hintId} errorId={errorId} />
    </div>
  )
}
