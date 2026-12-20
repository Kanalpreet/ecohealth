import { useState } from 'react'
import { motion } from 'motion/react'
import { useNavigate } from 'react-router'
import { ArrowRight, Check, Users } from 'lucide-react'
import { ConditionSuggestions } from '../../components/family/ConditionSuggestions'
import { MemberForm } from '../../components/family/MemberForm'
import { RoutineEditor } from '../../components/family/RoutineEditor'
import { LocationPicker } from '../../components/map/LocationPicker'
import { Logo } from '../../components/public/Logo'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Skeleton } from '../../components/ui/Skeleton'
import { useAuth } from '../../hooks/useAuth'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { useMotionSafe } from '../../hooks/useMotionSafe'
import { useMemberMutations, useMembers, useUpdateMe } from '../../hooks/useFamily'
import { useToast } from '../../hooks/useToast'
import { cn } from '../../lib/cn'
import { conditionLabel, relationLabel } from '../../lib/family'
import { browserTimezone, roundPoint, userHome } from '../../lib/geo'
import { PAGE_ENTER } from '../../lib/motion'

const STEPS = ['Account', 'About you', 'Family', 'Home area']

function StepIndicator({ current }) {
  return (
    <ol aria-label="Setup progress" className="flex flex-wrap items-center justify-center gap-2 sm:gap-4">
      {STEPS.map((label, i) => {
        const done = i < current
        const active = i === current
        return (
          <li key={label} className="flex items-center gap-2 sm:gap-4">
            <span
              aria-current={active ? 'step' : undefined}
              className={cn(
                'flex items-center gap-2 rounded-pill px-3 py-1.5 text-sm font-semibold',
                active ? 'bg-brand-soft text-brand-hover' : done ? 'text-ink' : 'text-muted',
              )}
            >
              <span
                className={cn(
                  'flex size-7 items-center justify-center rounded-full text-xs font-bold',
                  done ? 'bg-brand text-white' : active ? 'bg-brand text-white' : 'bg-surface ring-1 ring-line-strong/50',
                )}
              >
                {done ? <Check aria-hidden="true" size={14} /> : i + 1}
              </span>
              {label}
              {done && <span className="sr-only"> (done)</span>}
            </span>
            {i < STEPS.length - 1 && <span aria-hidden="true" className="hidden h-px w-8 bg-line-strong/40 sm:block" />}
          </li>
        )
      })}
    </ol>
  )
}

function HomeStep({ onBack }) {
  const navigate = useNavigate()
  const { user } = useAuth()
  const updateMe = useUpdateMe()
  const [point, setPoint] = useState(userHome(user))
  const [placeName, setPlaceName] = useState(null)
  const [timezone, setTimezone] = useState(user?.timezone && userHome(user) ? user.timezone : browserTimezone())
  const [error, setError] = useState(null)

  async function save() {
    setError(null)
    const p = roundPoint(point)
    try {
      await updateMe.mutateAsync({ home_lat: p.lat, home_lon: p.lon, timezone })
      navigate('/dashboard', { replace: true })
    } catch (e) {
      setError(e.fieldErrors?.timezone ? `Time zone: ${e.fieldErrors.timezone}` : e.message)
    }
  }

  return (
    <section aria-labelledby="home-step-title" className="flex flex-col gap-6">
      <div className="text-center">
        <h1 id="home-step-title" className="text-h1 font-extrabold text-brand-hover">
          Where is home?
        </h1>
        <p className="mx-auto mt-2 max-w-xl text-muted">
          We use your area to check air quality and weather. Your location is rounded to about 1 km for privacy.
        </p>
      </div>
      {error && <Alert>{error}</Alert>}
      <LocationPicker
        value={point}
        placeName={placeName}
        onChange={(p, name) => {
          setPoint(p)
          setPlaceName(name)
        }}
        timezone={timezone}
        onTimezoneChange={setTimezone}
      />
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-between">
        <Button variant="ghost" onClick={onBack}>
          Back
        </Button>
        <Button icon={ArrowRight} onClick={save} disabled={!point} loading={updateMe.isPending} className="rounded-pill px-8">
          Go to dashboard
        </Button>
      </div>
    </section>
  )
}

function StepTitle({ id, title, text }) {
  return (
    <div className="text-center">
      <h1 id={id} className="text-h1 font-extrabold text-brand-hover">
        {title}
      </h1>
      <p className="mx-auto mt-2 max-w-xl text-muted">{text}</p>
    </div>
  )
}

/** "Bad request: relation: Extra inputs are not permitted" — the server's own words for an Alert. */
function serverMessage(error) {
  const details = Object.entries(error?.fieldErrors || {}).map(([field, msg]) => `${field.replaceAll('_', ' ')}: ${msg}`)
  return [error?.message || 'Something went wrong. Please try again.', ...details].join(' · ')
}

/**
 * Step 2: the signed-in person's own "self" member, always shown as a form (name prefilled
 * from the account, age, conditions from GET /conditions, other health information, routines).
 * - A member with is_self exists: the form edits it (PATCH /members/{id}) and routines can be
 *   added right here; Continue moves on once the age is saved.
 * - None yet: the form's "Continue" creates it (POST /members with relation "self") and moves
 *   on. If that fails, the server's error message is shown above the form.
 */
function AboutYouStep({ onDone }) {
  const { toast } = useToast()
  const { user } = useAuth()
  const members = useMembers()
  const m = useMemberMutations()
  const self = (members.data || []).find((member) => member.is_self)
  const [suggestFor, setSuggestFor] = useState(null)
  const [createError, setCreateError] = useState(null)

  async function save(body) {
    const saved = await m.update.mutateAsync({ id: self.id, changes: body })
    toast({ tone: 'success', title: 'Your profile is saved' })
    setSuggestFor(saved?.condition_suggestions?.length ? saved : null)
  }

  async function createAndContinue(body) {
    setCreateError(null)
    try {
      await m.create.mutateAsync({ ...body, relation: 'self' })
      toast({ tone: 'success', title: 'Your profile is saved' })
      onDone()
    } catch (error) {
      setCreateError(serverMessage(error))
    }
  }

  return (
    <section aria-labelledby="about-step-title" className="flex flex-col gap-6">
      <StepTitle
        id="about-step-title"
        title="About you"
        text="Your age and health shape your personal risk. You can add your daily routines too."
      />
      {members.isLoading && <Skeleton className="h-72 w-full" />}

      {!members.isLoading && self && (
        <>
          {suggestFor && <ConditionSuggestions member={suggestFor} onDone={() => setSuggestFor(null)} />}
          <div className="rounded-card border border-line bg-surface p-5 sm:p-6">
            <MemberForm key={`${self.id}-${self.updated_at || ''}`} member={self} isSelf onSubmit={save} submitLabel="Save my profile" />
          </div>
          <div className="rounded-card border border-line bg-surface p-5 sm:p-6">
            <RoutineEditor memberId={self.id} memberName={self.name} />
          </div>
          <div className="flex justify-end">
            <Button icon={ArrowRight} onClick={onDone} disabled={self.age == null} className="rounded-pill px-8">
              Continue
            </Button>
          </div>
          {self.age == null && <p className="-mt-4 text-right text-sm text-muted">Save your age to continue.</p>}
        </>
      )}

      {!members.isLoading && !self && (
        <>
          {createError && <Alert>{createError}</Alert>}
          <div className="rounded-card border border-line bg-surface p-5 sm:p-6">
            <MemberForm
              member={{ name: user?.name || '', age: '', conditions: [], health_notes: '' }}
              isSelf
              onSubmit={createAndContinue}
              submitLabel="Continue"
            />
          </div>
          <p className="text-sm text-muted">You can add your daily routines on the Family page after this step.</p>
        </>
      )}
    </section>
  )
}

/** Step 3: other family members (optional). */
function FamilyStep({ onDone, onBack }) {
  const { toast } = useToast()
  const members = useMembers()
  const m = useMemberMutations()
  const others = (members.data || []).filter((member) => !member.is_self)
  const [suggestFor, setSuggestFor] = useState(null)

  async function add(body) {
    const member = await m.create.mutateAsync(body)
    toast({ tone: 'success', title: `${member.name} added` })
    setSuggestFor(member?.condition_suggestions?.length ? member : null)
  }

  return (
    <section aria-labelledby="family-step-title" className="flex flex-col gap-6">
      <StepTitle
        id="family-step-title"
        title="Add family members"
        text="Add the people you look after. You can add their routines and more people later on the Family page."
      />

      {others.length > 0 && (
        <ul aria-label="Added so far" className="flex flex-wrap gap-2">
          {others.map((member) => (
            <li key={member.id} className="inline-flex items-center gap-2 rounded-pill bg-brand-soft px-3 py-1.5 text-sm font-semibold text-brand-hover">
              <Users aria-hidden="true" size={14} />
              {member.name}, {member.age}
              {relationLabel(member.relation) && <span className="font-normal">({relationLabel(member.relation)})</span>}
              {member.conditions.length > 0 && <span className="font-normal">· {member.conditions.map(conditionLabel).join(', ')}</span>}
            </li>
          ))}
        </ul>
      )}

      {suggestFor && <ConditionSuggestions member={suggestFor} onDone={() => setSuggestFor(null)} />}

      <div className="rounded-card border border-line bg-surface p-5 sm:p-6">
        <MemberForm onSubmit={add} submitLabel={others.length ? 'Add another member' : 'Add member'} />
      </div>

      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-between">
        <Button variant="ghost" onClick={onBack}>
          Back
        </Button>
        <Button icon={ArrowRight} onClick={onDone} className="rounded-pill px-8">
          {others.length ? 'Continue' : 'Skip for now'}
        </Button>
      </div>
    </section>
  )
}

/** /onboarding: Account (done) -> About you (self member) -> Family (optional) -> Home area (PATCH /me). */
export function OnboardingPage() {
  useDocumentTitle('Set up')
  const [step, setStepState] = useState(1)
  const enter = useMotionSafe(PAGE_ENTER)
  // The Continue / Back buttons sit at the bottom of long forms: start each step at the top,
  // so people see the new step's title instead of landing in the middle of its form.
  const setStep = (next) => {
    setStepState(next)
    window.scrollTo({ top: 0 })
  }
  return (
    <div className="min-h-dvh px-gutter py-6 sm:px-6">
      <header className="mx-auto flex max-w-4xl items-center">
        <Logo to="/" />
      </header>
      <main id="main" className="mx-auto mt-6 max-w-4xl rounded-panel border border-line bg-surface/80 p-5 shadow-card sm:p-10">
        <StepIndicator current={step} />
        <motion.div key={step} className="mt-8" {...enter}>
          {step === 1 && <AboutYouStep onDone={() => setStep(2)} />}
          {step === 2 && <FamilyStep onDone={() => setStep(3)} onBack={() => setStep(1)} />}
          {step === 3 && <HomeStep onBack={() => setStep(2)} />}
        </motion.div>
      </main>
    </div>
  )
}
