import { useId, useState } from 'react'
import { useNavigate } from 'react-router'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { Bell, BellRing, Bookmark, Clock, Database, Download, LogOut, Mail, MapPin, Pencil, Phone, Plus, Save, Trash2, TriangleAlert, User } from 'lucide-react'
import { LocationPicker } from '../../components/map/LocationPicker'
import { SafeMap } from '../../components/map/SafeMap'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Drawer } from '../../components/ui/Drawer'
import { ErrorState } from '../../components/ui/ErrorState'
import { Input } from '../../components/ui/Input'
import { Modal } from '../../components/ui/Modal'
import { Select } from '../../components/ui/Select'
import { Skeleton } from '../../components/ui/Skeleton'
import { useAuth } from '../../hooks/useAuth'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { useMembers, useUpdateMe } from '../../hooks/useFamily'
import { useCreateMemory, useDeleteMemory, useMemory } from '../../hooks/useChat'
import { useAlertSettings, useUpdateAlertSettings } from '../../hooks/useTripsAlerts'
import { useToast } from '../../hooks/useToast'
import { applyServerErrors } from '../../lib/formErrors'
import { formatCoords, roundPoint, timezoneOptions, userHome } from '../../lib/geo'
import { profileSchema } from '../../lib/validation'
import { cn } from '../../lib/cn'
import * as api from '../../services/api'


function Section({ icon: Icon, title, description, id, tone, children }) {
  const headingId = useId()
  return (
    <section
      id={id}
      aria-labelledby={headingId}
      className={cn(
        'scroll-mt-24 rounded-card border p-5 shadow-card sm:p-6',
        tone === 'danger' ? 'border-danger/30 bg-danger-soft' : 'border-line bg-surface',
      )}
    >
      <div className="flex items-start gap-3">
        <span
          className={cn(
            'flex size-11 shrink-0 items-center justify-center rounded-pill',
            tone === 'danger' ? 'bg-surface text-danger' : 'bg-brand-soft text-accent',
          )}
        >
          <Icon aria-hidden="true" size={20} />
        </span>
        <div>
          <h2 id={headingId} className="text-h3 font-bold text-ink">
            {title}
          </h2>
          {description && <p className="text-sm text-muted">{description}</p>}
        </div>
      </div>
      <div className="mt-5">{children}</div>
    </section>
  )
}

function ProfileSection({ user }) {
  const { toast } = useToast()
  const updateMe = useUpdateMe()
  const [formError, setFormError] = useState(null)
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isDirty },
  } = useForm({ resolver: zodResolver(profileSchema), values: { name: user.name, timezone: user.timezone } })

  async function save(values) {
    setFormError(null)
    try {
      await updateMe.mutateAsync(values)
      toast({ tone: 'success', title: 'Profile saved' })
    } catch (error) {
      setFormError(applyServerErrors(error, setError, ['name', 'timezone']))
    }
  }

  return (
    <Section icon={User} title="Profile" description="Your account details.">
      <form onSubmit={handleSubmit(save)} noValidate className="flex flex-col gap-4">
        {formError && <Alert>{formError}</Alert>}
        <Input label="Name" autoComplete="name" error={errors.name?.message} {...register('name')} />
        <Input label="Email" type="email" value={user.email} readOnly disabled hint="Email changes aren't available yet." />
        <Select label="Time zone" options={timezoneOptions(user.timezone)} error={errors.timezone?.message} hint="Routine times and safe hours use this time zone." {...register('timezone')} />
        <div className="flex justify-end">
          <Button type="submit" icon={Save} loading={updateMe.isPending} disabled={!isDirty}>
            Save profile
          </Button>
        </div>
      </form>
    </Section>
  )
}

function HomeAreaSection({ user }) {
  const { toast } = useToast()
  const updateMe = useUpdateMe()
  const home = userHome(user)
  const [open, setOpen] = useState(false)
  const [point, setPoint] = useState(home)
  const [placeName, setPlaceName] = useState(null)
  const [error, setError] = useState(null)

  function openPicker() {
    setPoint(home)
    setPlaceName(null)
    setError(null)
    setOpen(true)
  }

  async function save() {
    setError(null)
    const p = roundPoint(point)
    try {
      await updateMe.mutateAsync({ home_lat: p.lat, home_lon: p.lon })
      toast({ tone: 'success', title: 'Home area updated' })
      setOpen(false)
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <Section id="home-area" icon={MapPin} title="Home area" description="Your primary location for air and weather updates.">
      <div className="grid gap-4 md:grid-cols-[1fr_auto] md:items-center">
        {home ? (
          <SafeMap point={home} interactive={false} zoom={11} className="h-48 w-full rounded-card ring-1 ring-line" label="Map preview of your home area" />
        ) : (
          <p className="rounded-card bg-subtle p-4 text-sm text-muted">No home area set yet.</p>
        )}
        <div className="flex flex-col gap-3 md:w-56">
          <p className="flex items-center gap-2 font-semibold text-ink">
            <MapPin aria-hidden="true" size={18} className="text-accent" />
            <span className="tabular-nums">{formatCoords(home)}</span>
          </p>
          <p className="text-xs text-muted">Rounded to about 1 km. Your exact location is never stored.</p>
          <Button variant="secondary" icon={Pencil} onClick={openPicker}>
            Change
          </Button>
        </div>
      </div>

      <Drawer
        open={open}
        onClose={() => setOpen(false)}
        title="Change home area"
        className="sm:w-[40rem]"
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)} disabled={updateMe.isPending}>
              Cancel
            </Button>
            <Button icon={Save} onClick={save} loading={updateMe.isPending} disabled={!point} className="ml-auto">
              Save home area
            </Button>
          </>
        }
      >
        {error && <Alert className="mb-4">{error}</Alert>}
        {open && (
          <LocationPicker
            value={point}
            placeName={placeName}
            onChange={(p, name) => {
              setPoint(p)
              setPlaceName(name)
            }}
          />
        )}
      </Drawer>
    </Section>
  )
}

function Switch({ checked, onChange, label, disabled }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-6 w-11 shrink-0 rounded-pill transition-colors disabled:opacity-60',
        checked ? 'bg-brand' : 'bg-line-strong/50',
      )}
    >
      <span className={cn('absolute top-0.5 size-5 rounded-full bg-surface shadow-card transition-transform', checked ? 'translate-x-[1.375rem]' : 'translate-x-0.5')} />
    </button>
  )
}

/**
 * Alerts: GET/PATCH /me/alert-settings. Browser push permission is NOT requested here;
 * the switch only stores the preference (push arrives with backend work).
 */
function AlertsSection() {
  const { toast } = useToast()
  const settings = useAlertSettings()
  const update = useUpdateAlertSettings()
  const s = settings.data

  async function save(changes) {
    try {
      await update.mutateAsync(changes)
      toast({ tone: 'success', title: 'Alert settings saved' })
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't save alert settings", description: error.message })
    }
  }

  if (settings.isLoading) {
    return (
      <Section icon={Bell} title="Alerts" description="Choose how and when you want to get updates.">
        <Skeleton className="h-32 w-full" />
      </Section>
    )
  }

  if (settings.isError || !s) {
    return (
      <Section icon={Bell} title="Alerts" description="Choose how and when you want to get updates.">
        <ErrorState title="Alert settings didn't load" error={settings.error} onRetry={() => settings.refetch()} />
      </Section>
    )
  }

  return (
    <Section icon={Bell} title="Alerts" description="Choose how and when you want to get updates.">
      <ul className="flex flex-col divide-y divide-line">
        <li className="flex items-center gap-3 py-3">
          <Mail aria-hidden="true" size={18} className="text-muted" />
          <span className="flex-1 text-sm text-ink">Daily brief by email</span>
          <Switch checked={s.daily_brief_email} onChange={(v) => save({ daily_brief_email: v })} label="Daily brief by email" disabled={update.isPending} />
        </li>
        <li className="flex items-center gap-3 py-3">
          <BellRing aria-hidden="true" size={18} className="text-muted" />
          <span className="flex-1 text-sm text-ink">
            Browser notifications
            <span className="block text-xs text-muted">Your browser will ask for permission when notifications launch.</span>
          </span>
          <Switch checked={s.browser_push} onChange={(v) => save({ browser_push: v })} label="Browser notifications" disabled={update.isPending} />
        </li>
        <li className="flex flex-col gap-3 py-3 sm:flex-row sm:items-end">
          <span className="flex flex-1 items-center gap-3 text-sm text-ink">
            <Clock aria-hidden="true" size={18} className="text-muted" />
            <span>
              Quiet hours
              <span className="block text-xs text-muted">No notifications during this time (your time zone).</span>
            </span>
          </span>
          <div className="grid grid-cols-2 gap-2 sm:w-64">
            <Input label="From" type="time" defaultValue={s.quiet_start} onBlur={(e) => e.target.value && e.target.value !== s.quiet_start && save({ quiet_start: e.target.value })} />
            <Input label="To" type="time" defaultValue={s.quiet_end} onBlur={(e) => e.target.value && e.target.value !== s.quiet_end && save({ quiet_end: e.target.value })} />
          </div>
        </li>
      </ul>
    </Section>
  )
}

function DataSection() {
  const { toast } = useToast()
  const [busy, setBusy] = useState(false)

  async function download() {
    setBusy(true)
    try {
      const data = await api.exportMe()
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `ecohealth-data-${new Date().toISOString().slice(0, 10)}.json`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      toast({ tone: 'success', title: 'Your data was downloaded' })
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't download your data", description: error.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Section icon={Database} title="Your data" description="Get a copy of your account, family members and routines (JSON).">
      <Button variant="secondary" icon={Download} onClick={download} loading={busy}>
        Download my data
      </Button>
    </Section>
  )
}

function DangerSection() {
  const navigate = useNavigate()
  const { logout } = useAuth()
  const { toast } = useToast()
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function remove() {
    setBusy(true)
    setError(null)
    try {
      await api.deleteMe()
      // Leave the protected area first: clearing the session while still on /settings
      // would make the route guard redirect to /login instead of the home page.
      navigate('/', { replace: true })
      await logout()
      toast({ tone: 'info', title: 'Your account was deleted', description: 'All of your data has been removed.' })
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <Section icon={TriangleAlert} title="Danger zone" tone="danger">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-ink">This permanently deletes your account and all family data. It can't be undone.</p>
        <Button variant="danger" icon={Trash2} onClick={() => setOpen(true)}>
          Delete account
        </Button>
      </div>
      <Modal
        open={open}
        onClose={() => !busy && (setOpen(false), setTyped(''))}
        title="Delete your account?"
        description="Your account, family members and routines will be deleted permanently. Type DELETE to confirm."
        footer={
          <>
            <Button variant="secondary" onClick={() => (setOpen(false), setTyped(''))} disabled={busy}>
              Cancel
            </Button>
            <Button variant="danger" onClick={remove} loading={busy} disabled={typed !== 'DELETE'}>
              Delete account
            </Button>
          </>
        }
      >
        {error && <Alert className="mb-3">{error}</Alert>}
        <Input label="Type DELETE to confirm" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
      </Modal>
    </Section>
  )
}

/** /settings: profile, home area, alerts (coming soon), data export, delete account, log out. */
const MAX_CONTACTS = 3
const PHONE_RE = /^\+?[0-9][0-9 ()-]{5,19}$/

/** Up to 3 emergency contacts (PATCH /me { emergency_contacts }), shown on the dashboard. */
function EmergencyContactsSection({ user }) {
  const { toast } = useToast()
  const updateMe = useUpdateMe()
  const [rows, setRows] = useState(() => (user.emergency_contacts?.length ? user.emergency_contacts : []).map((c) => ({ ...c })))
  const [errors, setErrors] = useState({})

  const setRow = (i, patch) => setRows((cur) => cur.map((r, j) => (j === i ? { ...r, ...patch } : r)))

  function validate() {
    const next = {}
    rows.forEach((r, i) => {
      if (!r.name.trim()) next[`name-${i}`] = 'Enter a name.'
      else if (r.name.trim().length > 100) next[`name-${i}`] = 'Use at most 100 characters.'
      if (!PHONE_RE.test(r.phone.trim())) next[`phone-${i}`] = 'Enter a phone number, e.g. +91 98765 43210.'
    })
    setErrors(next)
    return Object.keys(next).length === 0
  }

  async function save(e) {
    e.preventDefault()
    if (!validate()) return
    try {
      await updateMe.mutateAsync({ emergency_contacts: rows.map((r) => ({ name: r.name.trim(), phone: r.phone.trim() })) })
      toast({ tone: 'success', title: 'Emergency contacts saved' })
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't save emergency contacts", description: error.message })
    }
  }

  return (
    <Section id="emergency" icon={Phone} title="Emergency contacts" description="Up to 3 people to call in an emergency. They are shown on your dashboard.">
      <form onSubmit={save} noValidate className="flex flex-col gap-4">
        {rows.length === 0 && <p className="text-sm text-muted">No emergency contacts yet.</p>}
        {rows.map((r, i) => (
          <fieldset key={i} className="grid gap-3 rounded-card bg-subtle p-3 ring-1 ring-line ring-inset sm:grid-cols-[1fr_1fr_auto] sm:items-start">
            <legend className="sr-only">Contact {i + 1}</legend>
            <Input label="Name" value={r.name} maxLength={100} autoComplete="off" error={errors[`name-${i}`]} onChange={(e) => setRow(i, { name: e.target.value })} />
            <Input label="Phone" type="tel" inputMode="tel" value={r.phone} autoComplete="off" error={errors[`phone-${i}`]} onChange={(e) => setRow(i, { phone: e.target.value })} />
            <Button
              variant="ghost"
              icon={Trash2}
              onClick={() => setRows((cur) => cur.filter((_, j) => j !== i))}
              className="text-danger sm:mt-7"
              aria-label={`Remove contact ${i + 1}`}
            />
          </fieldset>
        ))}
        <div className="flex flex-wrap justify-between gap-2">
          <Button variant="secondary" icon={Plus} onClick={() => setRows((cur) => [...cur, { name: '', phone: '' }])} disabled={rows.length >= MAX_CONTACTS}>
            Add contact
          </Button>
          <Button type="submit" icon={Save} loading={updateMe.isPending}>
            Save contacts
          </Button>
        </div>
      </form>
    </Section>
  )
}

/** "What EcoHealth remembers" (GET/POST/DELETE /memory): notes the assistant uses, per member or general. */
function MemorySection() {
  const { toast } = useToast()
  const memory = useMemory()
  const members = useMembers()
  const add = useCreateMemory()
  const remove = useDeleteMemory()
  const [text, setText] = useState('')
  const [memberId, setMemberId] = useState('')
  const missing = memory.error?.status === 404 || memory.error?.status === 501
  const items = memory.data || []

  async function save(e) {
    e.preventDefault()
    if (!text.trim()) return
    try {
      await add.mutateAsync({ memberId: memberId || undefined, text: text.trim() })
      setText('')
      setMemberId('')
      toast({ tone: 'success', title: 'Note saved' })
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't save the note", description: error.message })
    }
  }

  async function del(item) {
    try {
      await remove.mutateAsync(item.id)
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't delete the note", description: error.message })
    }
  }

  return (
    <Section id="memory" icon={Bookmark} title="What EcoHealth remembers" description="Notes the assistant uses when it answers your questions. Delete anything you don't want it to know.">
      {memory.isLoading && <Skeleton className="h-24 w-full" />}
      {missing && <p className="text-sm text-muted">Memory isn&apos;t available yet. Please check back later.</p>}
      {memory.isError && !missing && <p className="text-sm text-danger">Notes didn&apos;t load: {memory.error.message}</p>}
      {memory.isSuccess && (
        <div className="flex flex-col gap-4">
          {items.length === 0 ? (
            <p className="text-sm text-muted">Nothing saved yet.</p>
          ) : (
            <ul className="flex flex-col divide-y divide-line">
              {items.map((item) => (
                <li key={item.id} className="flex items-start gap-3 py-2.5">
                  <div className="min-w-0 flex-1 text-sm">
                    <p className="text-ink">
                      {item.member_name && <span className="font-semibold">{item.member_name}: </span>}
                      {item.text}
                    </p>
                    {item.source && <p className="text-xs text-muted">From {item.source === 'chat' ? 'a chat' : item.source}</p>}
                  </div>
                  <button
                    type="button"
                    onClick={() => del(item)}
                    disabled={remove.isPending}
                    aria-label={`Delete note: ${item.text}`}
                    className="flex size-11 shrink-0 items-center justify-center rounded-control text-muted hover:bg-subtle hover:text-danger"
                  >
                    <Trash2 aria-hidden="true" size={15} />
                  </button>
                </li>
              ))}
            </ul>
          )}
          <form onSubmit={save} className="flex flex-col gap-3 rounded-card bg-subtle p-3 ring-1 ring-line ring-inset">
            <p className="text-sm font-semibold text-ink">Add a note</p>
            <Select
              label="About (optional)"
              value={memberId}
              onChange={(e) => setMemberId(e.target.value)}
              options={[{ value: '', label: 'The whole family' }, ...(members.data || []).map((m) => ({ value: m.id, label: m.name }))]}
            />
            <Input label="Note" value={text} maxLength={300} placeholder="e.g. Papa walks at 6 AM" onChange={(e) => setText(e.target.value)} />
            <Button type="submit" icon={Plus} loading={add.isPending} disabled={!text.trim()} className="self-end">
              Add note
            </Button>
          </form>
        </div>
      )}
    </Section>
  )
}

export function SettingsPage() {
  useDocumentTitle('Settings')
  const { user, logout } = useAuth()
  if (!user) return <Skeleton className="h-64 w-full" />
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-h1 font-extrabold text-brand-hover">Settings</h1>
        <p className="mt-1 text-muted">Manage your account, location, alerts, emergency contacts and data.</p>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <ProfileSection user={user} />
        <HomeAreaSection user={user} />
        <AlertsSection />
        <EmergencyContactsSection user={user} />
        <MemorySection />
        <DataSection />
      </div>
      <DangerSection />
      <div>
        <Button variant="secondary" icon={LogOut} onClick={logout}>
          Log out
        </Button>
      </div>
    </div>
  )
}
