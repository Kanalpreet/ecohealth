import { useState } from 'react'
import { LocateFixed, MapPin, ShieldCheck } from 'lucide-react'
import { formatCoords, formatPlaceName, roundPoint, timezoneOptions } from '../../lib/geo'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { Select } from '../ui/Select'
import { PlaceSearch } from '../ui/PlaceSearch'
import { SafeMap } from './SafeMap'

/**
 * Home-area picker used by onboarding and Settings. Controlled:
 *   value: { lat, lon } | null (rounded), onChange(point, placeName?)
 *   timezone, onTimezoneChange
 * Three ways to choose: current location (asked only when clicked), India place search
 * (GET /places/search, PlaceSearch) and clicking the map. Every point is rounded
 * to 2 decimals (~1 km) before it is shown or stored.
 */
export function LocationPicker({ value, onChange, timezone, onTimezoneChange, placeName }) {
  const [geo, setGeo] = useState({ busy: false, error: null })

  function locateMe() {
    if (!('geolocation' in navigator)) {
      setGeo({ busy: false, error: "Your browser can't share your location. Search for your area instead." })
      return
    }
    setGeo({ busy: true, error: null })
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setGeo({ busy: false, error: null })
        onChange(roundPoint({ lat: pos.coords.latitude, lon: pos.coords.longitude }), null)
      },
      (err) => {
        const msg =
          err.code === err.PERMISSION_DENIED
            ? 'Location permission was denied. Search for your area or click the map instead.'
            : "We couldn't get your location. Search for your area or click the map instead."
        setGeo({ busy: false, error: msg })
      },
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 10 * 60_000 },
    )
  }

  function pickPlace(place) {
    onChange(roundPoint(place), formatPlaceName(place))
    onTimezoneChange?.('Asia/Kolkata') // place search is India only
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="grid items-start gap-3 sm:grid-cols-[auto_1fr]">
        <Button variant="secondary" icon={LocateFixed} loading={geo.busy} onClick={locateMe} className="rounded-pill">
          Use my current location
        </Button>
        <PlaceSearch
          label="Search for your area"
          labelHidden
          placeholder="Search for your area (city, locality)"
          onSelect={pickPlace}
          unavailableHint="You can use your current location or click the map instead."
        />
      </div>

      {geo.error && <Alert>{geo.error}</Alert>}


      {/* Lazy, and never crashes the page: falls back to coordinate inputs if the map fails. */}
      <SafeMap point={value} onPick={(p) => onChange(p, null)} className="min-h-72 h-72 w-full rounded-card ring-1 ring-line" label="Map: click to set your home area" />


      <div className="flex flex-col gap-4 rounded-card bg-brand-soft p-4 sm:flex-row sm:items-end">
        <div className="flex-1">
          <p className="flex items-center gap-2 font-semibold text-ink">
            <MapPin aria-hidden="true" size={18} className="text-accent" />
            {value ? (
              <span>
                Selected: <span className="tabular-nums">{formatCoords(value)}</span>
                {placeName && <span className="font-normal text-muted"> · {placeName}</span>}
              </span>
            ) : (
              'No area selected yet'
            )}
          </p>
          <p className="mt-1 flex items-start gap-2 text-sm text-muted">
            <ShieldCheck aria-hidden="true" size={16} className="mt-0.5 shrink-0 text-accent" />
            Rounded to about 1 km for privacy. We never store your exact location.
          </p>
        </div>
        {onTimezoneChange && (
          <Select
            label="Time zone"
            value={timezone}
            onChange={(e) => onTimezoneChange(e.target.value)}
            options={timezoneOptions(timezone)}
            className="sm:w-64"
          />
        )}
      </div>
    </div>
  )
}
