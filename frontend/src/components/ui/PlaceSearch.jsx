import { useId, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { MapPin, Search } from 'lucide-react'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import { cn } from '../../lib/cn'
import { controlClasses } from '../../lib/field'
import { formatPlaceName } from '../../lib/geo'
import { formatElevation } from '../../lib/trips'
import { searchPlaces } from '../../services/api'
import { Spinner } from './Spinner'

/**
 * India place search (GET /places/search), used for the home area (onboarding, Settings) and
 * every trip stop. Debounced 300 ms, searches from 2 characters, shows "Name, District, State".
 *
 * Keyboard: ↓/↑ move through the results, Enter picks, Escape closes (ARIA combobox +
 * listbox with aria-activedescendant). onSelect(place) gets
 * { name, state, district, country, lat, lon, elevation_m, kind }.
 * If the endpoint is missing or fails, a short friendly message is shown (`unavailableHint`).
 */
export function PlaceSearch({ label, labelHidden = false, placeholder = 'Search a city, town or place in India', onSelect, showElevation = false, unavailableHint, className }) {
  const id = useId()
  const listId = `${id}-list`
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const term = useDebouncedValue(text.trim(), 300)

  const search = useQuery({
    queryKey: ['places', term],
    queryFn: ({ signal }) => searchPlaces(term, { signal }),
    enabled: term.length >= 2,
    staleTime: 10 * 60_000,
    retry: false,
  })
  const results = term.length >= 2 ? search.data || [] : []
  const showList = open && results.length > 0

  function pick(place) {
    onSelect(place)
    setText('')
    setOpen(false)
    setActive(-1)
  }

  function onKeyDown(e) {
    if (e.key === 'ArrowDown' && results.length) {
      e.preventDefault()
      setOpen(true)
      setActive((i) => (i + 1) % results.length)
    } else if (e.key === 'ArrowUp' && results.length) {
      e.preventDefault()
      setOpen(true)
      setActive((i) => (i <= 0 ? results.length - 1 : i - 1))
    } else if (e.key === 'Enter' && showList) {
      e.preventDefault()
      pick(results[active >= 0 ? active : 0])
    } else if (e.key === 'Escape') {
      setOpen(false)
      setActive(-1)
    }
  }

  return (
    <div className={cn('flex flex-col gap-2', className)}>
      <label htmlFor={id} className={labelHidden ? 'sr-only' : 'text-sm font-semibold text-ink'}>
        {label}
      </label>
      <div className="relative">
        <Search aria-hidden="true" size={18} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted" />
        <input
          id={id}
          type="search"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={showList}
          aria-controls={listId}
          aria-activedescendant={showList && active >= 0 ? `${listId}-${active}` : undefined}
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            setOpen(true)
            setActive(-1)
          }}
          onKeyDown={onKeyDown}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          onFocus={() => setOpen(true)}
          placeholder={placeholder}
          autoComplete="off"
          className={cn(controlClasses, 'rounded-pill border-line-strong pl-10')}
        />
      </div>

      <div aria-live="polite">
        {term.length >= 2 && search.isFetching && <Spinner label="Searching places" />}
        {term.length >= 2 && search.isError && (
          <p className="text-sm text-muted">
            Place search isn't available right now.{unavailableHint ? ` ${unavailableHint}` : ' Please try again later.'}
          </p>
        )}
        {term.length >= 2 && search.isSuccess && results.length === 0 && (
          <p className="text-sm text-muted">No places in India found for “{term}”. Try another spelling.</p>
        )}
      </div>

      {showList && (
        <ul id={listId} role="listbox" aria-label="Places" className="flex max-h-60 flex-col gap-1 overflow-y-auto rounded-card border border-line bg-surface p-1.5 shadow-card">
          {results.map((place, i) => (
            <li
              key={`${place.name}-${place.lat}-${place.lon}`}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()} // keep focus in the input until the click
              onClick={() => pick(place)}
              onMouseEnter={() => setActive(i)}
              className={cn('flex min-h-11 cursor-pointer items-start gap-2 rounded-control px-3 py-2 text-sm', i === active ? 'bg-brand-soft' : 'hover:bg-subtle')}
            >
              <MapPin aria-hidden="true" size={16} className="mt-0.5 shrink-0 text-accent" />
              <span>
                <span className="font-semibold text-ink">{formatPlaceName(place)}</span>
                {showElevation && typeof place.elevation_m === 'number' && <span className="text-muted"> · {formatElevation(place.elevation_m)}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
