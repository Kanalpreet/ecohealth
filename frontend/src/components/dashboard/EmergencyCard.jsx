import { Link } from 'react-router'
import { Hospital, Info, Phone, Siren, UserRound } from 'lucide-react'
import { useEmergency } from '../../hooks/useFamily'
import { Skeleton } from '../ui/Skeleton'

function CallButton({ phone, name }) {
  return (
    <a
      href={`tel:${phone.replace(/[^\d+]/g, '')}`}
      className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-pill bg-brand px-4 text-sm font-semibold text-white shadow-card hover:bg-brand-hover"
    >
      <Phone aria-hidden="true" size={15} /> Call<span className="sr-only"> {name}</span>
    </a>
  )
}

/**
 * Dashboard "Emergency" card (GET /me/emergency): the 3 nearest hospitals to home (name,
 * distance, a call button when a phone number is known) and the user's emergency contacts.
 * If the endpoint is missing or fails, a short friendly message is shown.
 */
export function EmergencyCard() {
  const emergency = useEmergency()
  const data = emergency.data
  const hospitals = (data?.hospitals || []).slice(0, 3)
  const contacts = data?.contacts || []

  return (
    <section aria-labelledby="emergency-title" className="rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
      <h2 id="emergency-title" className="flex items-center gap-2 text-h3 font-bold text-ink">
        <Siren aria-hidden="true" size={20} className="text-danger" />
        Emergency
      </h2>

      {emergency.isLoading && <Skeleton className="mt-4 h-32 w-full" />}
      {emergency.isError && <p className="mt-3 text-sm text-muted">Emergency information isn't available right now. Please try again later.</p>}

      {data && (
        <div className="mt-4 grid gap-6 md:grid-cols-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-bold text-ink">
              <Hospital aria-hidden="true" size={16} className="text-accent" /> Nearest hospitals
            </h3>
            {/* A failed lookup must not look like "none nearby" (hospitals_status from the API). */}
            {hospitals.length === 0 && data.hospitals_status === 'unavailable' ? (
              <div role="status" className="mt-2 flex items-start gap-2 rounded-control bg-risk-moderate p-3 text-sm text-risk-moderate-ink">
                <Info aria-hidden="true" size={16} className="mt-0.5 shrink-0" />
                <span>
                  Couldn't fetch hospitals right now (the map service is busy).{' '}
                  <button type="button" onClick={() => emergency.refetch()} disabled={emergency.isFetching} className="font-semibold underline underline-offset-2">
                    {emergency.isFetching ? 'Trying…' : 'Try again'}
                  </button>
                </span>
              </div>
            ) : hospitals.length === 0 ? (
              <p className="mt-2 text-sm text-muted">No hospital is recorded in OpenStreetMap within 60 km of your home area.</p>
            ) : (
              <ul className="mt-2 flex flex-col divide-y divide-line">
                {hospitals.map((h, i) => (
                  <li key={`${h.name}-${i}`} className="flex items-center justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <p className="font-semibold text-ink">{h.name}</p>
                      <p className="text-sm text-muted">
                        {typeof h.distance_km === 'number' ? `${h.distance_km.toFixed(1)} km away` : 'Distance not available'}
                        {!h.phone && ' · no phone listed'}
                      </p>
                    </div>
                    {h.phone && <CallButton phone={h.phone} name={h.name} />}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div>
            <h3 className="flex items-center gap-2 text-sm font-bold text-ink">
              <UserRound aria-hidden="true" size={16} className="text-accent" /> Your emergency contacts
            </h3>
            {contacts.length === 0 ? (
              <p className="mt-2 text-sm text-muted">
                No contacts yet.{' '}
                <Link to="/settings#emergency" className="font-semibold text-accent underline-offset-4 hover:underline">
                  Add up to 3 in Settings
                </Link>
                .
              </p>
            ) : (
              <ul className="mt-2 flex flex-col divide-y divide-line">
                {contacts.map((c, i) => (
                  <li key={`${c.name}-${i}`} className="flex items-center justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <p className="font-semibold text-ink">{c.name}</p>
                      <p className="text-sm text-muted tabular-nums">{c.phone}</p>
                    </div>
                    <CallButton phone={c.phone} name={c.name} />
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}

      {data?.note && (
        <p className="mt-4 flex items-start gap-2 border-t border-line pt-4 text-xs text-muted">
          <Info aria-hidden="true" size={14} className="mt-0.5 shrink-0" /> {data.note}
        </p>
      )}
    </section>
  )
}
