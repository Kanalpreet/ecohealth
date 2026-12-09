import { BookOpen, Bot, CalendarClock, MessageSquareText, Network, Plane, ShieldCheck, Wind } from 'lucide-react'

/*
 * The AI agents behind EcoHealth's advice, as they appear in run traces (`event.agent`).
 * Each has an icon, a label and a colour pair (light background + dark text, AA contrast).
 * Names are matched loosely ("activity_planner", "Activity Planner", "activity-planner").
 */
const AGENTS = {
  supervisor: { label: 'Supervisor', icon: Network, className: 'bg-[#e8eefc] text-[#1e3a8a]' },
  environment: { label: 'Environment', icon: Wind, className: 'bg-[#e0f2f1] text-[#0f5a54]' },
  research: { label: 'Research', icon: BookOpen, className: 'bg-[#f3e8ff] text-[#5b21b6]' },
  activity_planner: { label: 'Activity Planner', icon: CalendarClock, className: 'bg-[#fef3c7] text-[#713f12]' },
  travel: { label: 'Travel', icon: Plane, className: 'bg-[#e0f2fe] text-[#075985]' },
  advisor: { label: 'Advisor', icon: MessageSquareText, className: 'bg-brand-soft text-brand-hover' },
  safety: { label: 'Safety', icon: ShieldCheck, className: 'bg-[#fee2e2] text-[#991b1b]' },
}
const UNKNOWN = { label: 'Agent', icon: Bot, className: 'bg-subtle text-ink' }

export function agentMeta(name) {
  const key = String(name || '')
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_')
    .replace(/_agent$/, '')
  const meta = AGENTS[key]
  if (meta) return meta
  return { ...UNKNOWN, label: name ? String(name).replaceAll('_', ' ') : UNKNOWN.label }
}

export const EVENT_LABELS = {
  plan: 'Plan',
  tool_call: 'Tool call',
  tool_result: 'Result',
  handoff: 'Hand-off',
  review: 'Review',
  revise: 'Revision',
  final: 'Final',
  error: 'Error',
}

export const RUN_KIND_LABELS = { advice_today: "Today's advice", daily_advice: "Today's advice", trip_advice: 'Trip advice' }

export function runKindLabel(kind) {
  return RUN_KIND_LABELS[kind] || (kind ? String(kind).replaceAll('_', ' ') : 'Run')
}

/** "850 ms", "2.4 s", "1 min 5 s". */
export function formatDuration(ms) {
  if (typeof ms !== 'number' || Number.isNaN(ms)) return ''
  if (ms < 1000) return `${Math.round(ms)} ms`
  const s = ms / 1000
  if (s < 60) return `${s < 10 ? s.toFixed(1) : Math.round(s)} s`
  return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`
}

/** Distinct agents in a list of trace events (in order of first appearance). */
export function agentsIn(events = []) {
  return [...new Set(events.map((e) => e.agent).filter(Boolean))]
}

/** Run length from the first to the last event timestamp (null if unknown). */
export function eventsSpanMs(events = []) {
  const times = events.map((e) => Date.parse(e.ts)).filter((t) => !Number.isNaN(t))
  if (times.length < 2) return null
  return Math.max(...times) - Math.min(...times)
}

/** The Supervisor's plan text from a run or its events (first "plan" event). */
export function planText(plan, events = []) {
  if (plan) return typeof plan === 'string' ? plan : Array.isArray(plan) ? plan.join(' → ') : plan.summary || JSON.stringify(plan)
  const ev = events.find((e) => e.type === 'plan')
  return ev ? ev.detail || ev.title : null
}

function clockParts(value) {
  if (typeof value !== 'string') return null
  const m = value.match(/(?:T|^)(\d{2}):(\d{2})/)
  return m ? { hour: Number(m[1]), minute: Number(m[2]) } : null
}

function clock({ hour, minute }, withSuffix = true) {
  const h = hour % 12 === 0 ? 12 : hour % 12
  const time = minute ? `${h}:${String(minute).padStart(2, '0')}` : `${h}`
  return withSuffix ? `${time} ${hour < 12 ? 'AM' : 'PM'}` : time
}

/** "7–9 AM", "11 AM–1 PM" from local "HH:MM" or "YYYY-MM-DDTHH:MM" strings. */
export function formatClockRange(start, end) {
  const a = clockParts(start)
  const b = clockParts(end)
  if (!a || !b) return null
  const sameHalf = (a.hour < 12) === (b.hour < 12)
  return sameHalf ? `${clock(a, false)}–${clock(b)}` : `${clock(a)}–${clock(b)}`
}
