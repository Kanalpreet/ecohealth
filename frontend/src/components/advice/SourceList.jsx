import { BookOpen, ExternalLink } from 'lucide-react'
import { cn } from '../../lib/cn'

/**
 * "Based on": the approved health sources behind a piece of advice or a chat answer
 * ([{ title, publisher, url | null }]). Publisher first (who said it), then the document
 * as a link: easy to scan. Shared by AdviceCard and the chat page so both look the same.
 */
export function SourceList({ sources, className, label = 'Based on' }) {
  if (!sources?.length) return null
  return (
    <div className={cn('border-t border-line pt-3', className)}>
      <p className="flex items-center gap-1.5 text-xs font-semibold text-muted">
        <BookOpen aria-hidden="true" size={13} /> {label}
      </p>
      <ul className="mt-1.5 flex flex-col gap-1.5">
        {sources.map((s) => (
          <li key={`${s.title}-${s.publisher}`} className="text-xs leading-snug">
            {s.publisher && <span className="block font-semibold text-ink">{s.publisher}</span>}
            {s.url ? (
              <a href={s.url} target="_blank" rel="noopener noreferrer" className="text-accent underline underline-offset-2 hover:text-brand-hover">
                {s.title}
                <ExternalLink aria-hidden="true" size={11} className="ml-1 inline align-baseline" />
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            ) : (
              <span className="text-muted">{s.title}</span>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
