import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ArrowLeft, ArrowRight, ArrowUpFromDot, CalendarDays, Check, ExternalLink, Hospital, Info, MapPin, Pencil, Phone, Plane, Route, Thermometer, Trash2, TriangleAlert, Users, Wind } from 'lucide-react'
import { AdviceCard } from '../../components/advice/AdviceCard'
import { SharedPacking, TravellerPersonalization } from '../../components/trips/PersonalizedPacking'
import { MapErrorBoundary } from '../../components/map/SafeMap'
import { Button } from '../../components/ui/Button'
import { EmptyState } from '../../components/ui/EmptyState'
import { ErrorState } from '../../components/ui/ErrorState'
import { ConfirmDialog } from '../../components/ui/Modal'
import { RiskBadge } from '../../components/ui/RiskBadge'
import { RiskLegend } from '../../components/ui/RiskLegend'
import { Skeleton } from '../../components/ui/Skeleton'
import { Spinner } from '../../components/ui/Spinner'
import { useTripAdvice } from '../../hooks/useAdvice'
import { useChecklistTicks } from '../../hooks/useChecklistTicks'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { useMembers } from '../../hooks/useFamily'
import { useNow } from '../../hooks/useRisk'
import { useToast } from '../../hooks/useToast'
import { travellerName, useTrip, useTripMutations, useTripPlan } from '../../hooks/useTripsAlerts'
import { timeAgo } from '../../lib/riskFormat'
import { splitChecklist } from '../../lib/tripPacking'
import { formatDateRange, formatElevation, tripTypeLabel } from '../../lib/trips'

const HOSPITAL_RETRY_MS = 45_000

const RouteMap = lazy(() => import('../../components/map/RouteMap'))

function Card({ title, icon: Icon, children, className }) {
  return (
    <section className={`rounded-card border border-line bg-surface p-5 shadow-card sm:p-6 ${className || ''}`}>
      <h2 className="flex items-center gap-2 text-h3 font-bold text-ink">
        {Icon && <Icon aria-hidden="true" size={20} className="text-accent" />}
        {title}
      </h2>
      <div className="mt-4">{children}</div>
    </section>
  )
}

function signed(value, unit, digits = 0) {
  if (typeof value !== 'number') return 'No data'
  const n = Math.abs(value).toLocaleString('en-US', { maximumFractionDigits: digits })
  return `${value > 0 ? '+' : value < 0 ? '−' : '±'}${n}${unit}`
}

/** One change on a leg ("Altitude +3,194 m"); text first so it never relies on colour. */
function LegChange({ icon: Icon, label, value }) {
  return (
    <li className="inline-flex items-center gap-1.5 rounded-pill bg-surface px-3 py-1 text-xs font-semibold text-ink ring-1 ring-line ring-inset">
      <Icon aria-hidden="true" size={13} className="text-accent" />
      {label} <span className="tabular-nums">{value}</span>
    </li>
  )
}

/**
 * "Journey": one step per leg between stops (plan.legs) with the altitude, temperature and
 * air-quality change and the precautions for that leg.
 */
function Journey({ legs }) {
  return (
    <Card title="Journey" icon={Route}>
      <ol className="flex flex-col gap-4 border-l-2 border-mint pl-4">
        {legs.map((leg, i) => (
          <li key={`${leg.from_name}-${leg.to_name}-${i}`} className="relative">
            <span aria-hidden="true" className="absolute top-1.5 -left-[1.4rem] size-2.5 rounded-full bg-brand ring-2 ring-surface" />
            <p className="font-semibold text-ink">
              {leg.from_name} <ArrowRight aria-label="to" size={14} className="inline text-muted" /> {leg.to_name}
            </p>
            <ul aria-label="Changes on this leg" className="mt-2 flex flex-wrap gap-2">
              <LegChange icon={ArrowUpFromDot} label="Altitude" value={signed(leg.altitude_change_m, ' m')} />
              <LegChange icon={Thermometer} label="Temperature" value={signed(leg.temp_change_c, ' °C', 1)} />
              <LegChange icon={Wind} label="Air (AQI)" value={signed(leg.aqi_change, '')} />
            </ul>
            {leg.precautions?.length > 0 && (
              <ul className="mt-2 flex flex-col gap-1 text-sm text-ink">
                {leg.precautions.map((p) => (
                  <li key={p} className="flex items-start gap-2">
                    <Check aria-hidden="true" size={15} className="mt-0.5 shrink-0 text-accent" /> {p}
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ol>
    </Card>
  )
}

/** /trips/:tripId: the trip, its Trip Health Plan (GET /trips/{id}/plan) and trip advice. */
export function TripDetailPage() {
  const { tripId } = useParams()
  const navigate = useNavigate()
  const { toast } = useToast()
  const now = useNow(60_000)
  const members = useMembers()
  const trip = useTrip(tripId)
  const plan = useTripPlan(tripId)
  // The backend keeps a slow hospital lookup running after answering: check once more
  // later, by which time it is usually in the cache.
  const lookupFailed = Boolean(plan.data?.hospital_lookup_failed)
  const autoRetried = useRef(false)
  const refetchPlan = plan.refetch // stable across renders (the query object is not)
  useEffect(() => {
    if (!lookupFailed || autoRetried.current) return undefined
    const t = setTimeout(() => {
      autoRetried.current = true
      refetchPlan()
    }, HOSPITAL_RETRY_MS)
    return () => clearTimeout(t)
  }, [lookupFailed, refetchPlan])
  const advice = useTripAdvice(tripId)
  const { ticks, toggle } = useChecklistTicks(tripId)
  const m = useTripMutations()
  const [confirm, setConfirm] = useState(false)
  useDocumentTitle(trip.data?.name || 'Trip')

  const t = trip.data
  const p = plan.data
  const name = (id) => travellerName(id, members.data)
  // Trip-wide warnings stay in the banner; ones only about certain people (a doctor's
  // check-up) are shown in that person's card. Older plans: the flat list.
  const tripWarnings = p?.warning_details?.length
    ? p.warning_details.filter((w) => !w.member_ids?.length || w.stop_position !== null).map((w) => w.message)
    : p?.warnings || []
  const personalCount = p ? splitChecklist(p).personal.reduce((n, d) => n + d.member_ids.length, 0) : 0

  async function remove() {
    try {
      await m.remove.mutateAsync(tripId)
      toast({ tone: 'success', title: 'Trip deleted' })
      navigate('/trips')
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't delete the trip", description: error.message })
      setConfirm(false)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <Link to="/trips" className="inline-flex min-h-11 items-center gap-1.5 self-start font-semibold text-accent underline-offset-4 hover:underline">
        <ArrowLeft aria-hidden="true" size={16} /> All trips
      </Link>
      {trip.isLoading && <Skeleton className="h-40 w-full" />}
      {/* 404: a plain "not found" with a way back (retrying can't help, and no error reference). */}
      {trip.isError && trip.error?.status === 404 && (
        <EmptyState
          icon={Plane}
          title="Trip not found"
          description="This trip doesn't exist or was deleted."
          action={<Button to="/trips">Back to trips</Button>}
        />
      )}
      {trip.isError && trip.error?.status !== 404 && (
        <ErrorState title="This trip didn't load" error={trip.error} onRetry={() => trip.refetch()} />
      )}

      {t && (
        <>
          <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
            <div>
              <h1 className="flex items-center gap-3 text-h1 font-extrabold text-brand-hover">
                <Plane aria-hidden="true" size={28} className="shrink-0" /> {t.name}
              </h1>
              <p className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-muted">
                <span className="flex items-center gap-1.5">
                  <CalendarDays aria-hidden="true" size={16} /> {formatDateRange(t.start_date, t.end_date)}
                </span>
                <span>{tripTypeLabel(t.trip_type)}</span>
                <span className="flex items-center gap-1.5">
                  <Users aria-hidden="true" size={16} /> {t.member_ids.map(name).join(', ')}
                </span>
              </p>
            </div>
            <div className="flex gap-2">
              <Button variant="secondary" icon={Pencil} to={`/trips/${tripId}/edit`}>
                Edit
              </Button>
              <Button variant="secondary" icon={Trash2} onClick={() => setConfirm(true)} className="text-danger">
                Delete
              </Button>
            </div>
          </div>

          {/* Route strip with elevations */}
          <section aria-label="Route" className="rounded-card border border-line bg-surface p-5 shadow-card">
            <ol className="flex flex-wrap items-center gap-2">
              {t.stops.map((s, i) => (
                <li key={`${s.place}-${i}`} className="flex items-center gap-2">
                  <span className="flex flex-col rounded-control bg-brand-soft px-3 py-2">
                    <span className="flex items-center gap-1.5 font-semibold text-ink">
                      <MapPin aria-hidden="true" size={14} className="text-accent" /> {s.place}
                    </span>
                    <span className="text-xs text-muted tabular-nums">{formatElevation(s.elevation_m ?? p?.stops?.[i]?.elevation_m)}</span>
                  </span>
                  {i < t.stops.length - 1 && <ArrowRight aria-label="then" size={16} className="text-muted" />}
                </li>
              ))}
            </ol>
            {t.stops.some((s) => typeof s.lat === 'number') && (
              <MapErrorBoundary fallback={null}>
                <Suspense fallback={<Skeleton className="mt-4 h-64 w-full" />}>
                  <RouteMap stops={t.stops.filter((s) => typeof s.lat === 'number')} className="mt-4 h-64 w-full ring-1 ring-line" />
                </Suspense>
              </MapErrorBoundary>
            )}
          </section>

          {plan.isLoading && (
            <div className="flex flex-col gap-3">
              <div role="status" className="flex items-start gap-3 rounded-control bg-brand-soft p-4 text-sm text-brand-hover">
                <Spinner label="Loading the trip health plan" size={18} className="text-brand-hover" />
                <span>
                  <span className="font-semibold">Building the trip health plan…</span> Checking weather, air quality and
                  altitude for every stop can take up to 20 seconds.
                </span>
              </div>
              <Skeleton className="h-48 w-full" />
            </div>
          )}
          {plan.isError && <ErrorState title="The trip health plan didn't load" error={plan.error} onRetry={() => plan.refetch()} />}
          {plan.isSuccess && !p && <p className="text-sm text-muted">No health plan is available for this trip yet.</p>}

          <AdviceCard query={advice} members={members.data} title="Trip advice" loadingText="Preparing advice for this trip…" />

          {p && (
            <>
              {tripWarnings.length > 0 && (
                <div role="alert" className="flex flex-col gap-1 rounded-card bg-danger-soft p-4 ring-1 ring-danger/25 ring-inset">
                  {tripWarnings.map((w) => (
                    <p key={w} className="flex items-start gap-2 font-semibold text-danger">
                      <TriangleAlert aria-hidden="true" size={18} className="mt-0.5 shrink-0" /> {w}
                    </p>
                  ))}
                </div>
              )}
              {p.acclimatisation_notes.length > 0 && (
                <div className="flex flex-col gap-1 rounded-card bg-brand-soft p-4 ring-1 ring-mint ring-inset">
                  {p.acclimatisation_notes.map((n) => (
                    <p key={n} className="flex items-start gap-2 font-semibold text-brand-hover">
                      <Info aria-hidden="true" size={18} className="mt-0.5 shrink-0" /> {n}
                    </p>
                  ))}
                </div>
              )}

              {p.legs?.length > 0 && <Journey legs={p.legs} />}

              <div className="grid gap-6 lg:grid-cols-2">
                <Card title="Traveller risk" icon={Users}>
                  {/* One per row: two columns inside this half-width card cut the badges off ("Very Hi…"). */}
                  <ul className="flex flex-col gap-2">
                    {p.travellers.map((tr) => (
                      <li key={tr.member_id} className="flex flex-wrap items-center justify-between gap-2 rounded-card bg-subtle p-3 ring-1 ring-line ring-inset">
                        <span className="min-w-0 truncate font-semibold text-ink">{name(tr.member_id)}</span>
                        <RiskBadge level={tr.level} score={tr.score} size="sm" />
                      </li>
                    ))}
                  </ul>
                  <RiskLegend className="mt-4" />
                  <h3 className="mt-5 text-sm font-bold text-ink">By stop</h3>
                  <ul className="mt-2 flex flex-col gap-2">
                    {p.stops.map((s, i) => (
                      <li key={`${s.place}-${i}`} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                        <span className="text-ink">
                          <span className="font-semibold">{s.place}</span> · {formatElevation(s.elevation_m)}
                          {typeof s.altitude_gain_m === 'number' && (
                            <span className="text-muted">
                              {' '}
                              <ArrowUpFromDot aria-hidden="true" size={12} className="inline" /> +{Math.round(s.altitude_gain_m).toLocaleString('en-US')} m
                            </span>
                          )}
                          {s.key_risks.length > 0 && <span className="text-muted"> · {s.key_risks.join(', ')}</span>}
                        </span>
                        <RiskBadge level={s.level} size="sm" />
                      </li>
                    ))}
                  </ul>
                </Card>

                <SharedPacking plan={p} ticks={ticks} toggle={toggle} personalCount={personalCount} />
              </div>

              <TravellerPersonalization plan={p} members={members.data} advice={advice.data} ticks={ticks} toggle={toggle} />

              <Card title="Nearest hospitals" icon={Hospital}>
                {/* A failed lookup is a warning with a retry, never styled like "none nearby". */}
                {p.hospital_lookup_failed && (
                  <div role="status" className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-control bg-risk-moderate p-3 text-sm text-risk-moderate-ink">
                    <span className="flex items-start gap-2">
                      <Info aria-hidden="true" size={16} className="mt-0.5 shrink-0" />
                      Couldn't fetch hospitals for every stop right now (the map service is busy). We keep trying in the background.
                    </span>
                    <button type="button" onClick={() => plan.refetch()} disabled={plan.isFetching} className="font-semibold underline underline-offset-2">
                      {plan.isFetching ? 'Checking…' : 'Try again'}
                    </button>
                  </div>
                )}
                {p.hospital_notes?.length > 0 && (
                  <ul className="mb-3 flex flex-col gap-1 text-sm text-muted">
                    {p.hospital_notes.map((note) => (
                      <li key={note} className="flex items-start gap-2">
                        <Info aria-hidden="true" size={15} className="mt-0.5 shrink-0" /> {note}
                      </li>
                    ))}
                  </ul>
                )}
                {p.hospitals.length === 0 ? (
                  !p.hospital_notes?.length && <p className="text-sm text-muted">No hospital information for this trip yet.</p>
                ) : (
                  <ul className="grid gap-3 md:grid-cols-2">
                    {p.hospitals.map((h, i) => (
                      <li key={`${h.name}-${i}`} className="flex flex-col gap-2 rounded-card bg-subtle p-4 ring-1 ring-line ring-inset">
                        <p className="font-semibold text-ink">{h.name}</p>
                        <p className="text-sm text-muted">
                          {typeof h.distance_km === 'number' ? `${h.distance_km.toFixed(1)} km away` : 'Distance not available'}
                          {h.place && ` · near ${h.place}`}
                        </p>
                        {h.phone && (
                          <a href={`tel:${h.phone}`} className="flex items-center gap-1.5 text-sm font-semibold text-accent underline-offset-4 hover:underline">
                            <Phone aria-hidden="true" size={14} /> {h.phone}
                          </a>
                        )}
                        <a
                          href={`https://www.openstreetmap.org/?mlat=${h.lat}&mlon=${h.lon}#map=15/${h.lat}/${h.lon}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex min-h-10 items-center gap-1.5 self-start rounded-pill px-3 text-sm font-semibold text-ink ring-1 ring-line-strong/50 hover:bg-surface"
                        >
                          <MapPin aria-hidden="true" size={14} /> View on map
                          <ExternalLink aria-hidden="true" size={13} />
                          <span className="sr-only"> (OpenStreetMap, opens in a new tab)</span>
                        </a>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>

              <footer className="flex flex-col gap-2 rounded-card bg-subtle p-4 text-sm text-ink ring-1 ring-line ring-inset">
                <p className="text-muted">Plan updated {timeAgo(p.generated_at, now)}.</p>
                <p>{p.disclaimer}</p>
              </footer>
            </>
          )}

          <ConfirmDialog
            open={confirm}
            onCancel={() => setConfirm(false)}
            onConfirm={remove}
            loading={m.remove.isPending}
            danger
            title="Delete this trip?"
            description="The trip and its health plan will be removed."
            confirmLabel="Delete trip"
          />
        </>
      )}
    </div>
  )
}
