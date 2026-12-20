/**
 * Turns agent-run trace events (GET /agent/runs/{id}/stream, docs/api-contract-phase2.md)
 * into plain-language steps a non-technical person can follow.
 *
 * The backend title stays visible as the specific detail ("Environment agent: AQI 90
 * (Satisfactory), 14 °C"); this file only adds the friendly headline ("Checking the air
 * quality and weather"). Nothing here is invented: unknown tools/types fall back to the
 * backend's own title.
 */

/** Agent ids from backend app/ai/agents/events.py AGENT_NAMES. */
export const AGENTS = {
  supervisor: { name: 'Supervisor', role: 'Plans the work and picks the specialists' },
  environment: { name: 'Environment agent', role: 'Air quality and weather' },
  activity_planner: { name: 'Activity Planner', role: 'Safest times to go out' },
  research: { name: 'Research agent', role: 'Approved health sources' },
  travel: { name: 'Travel agent', role: 'Trip plan and altitude' },
  writer: { name: 'Advisor', role: 'Writes the advice' },
  assistant: { name: 'Assistant writer', role: 'Writes the answer' },
  verifier: { name: 'Safety check', role: 'Checks every claim is safe and sourced' },
  system: { name: 'EcoHealth', role: 'Risk engine (fixed rules, not AI)' },
}

export function agentInfo(id) {
  return AGENTS[id] || { name: id, role: '' }
}

/** Tool name -> [while running, when done]. Tools: backend app/ai/tools/registry.py, chat_tools.py. */
const TOOLS = {
  get_current_conditions: ['Checking the air quality and weather right now', 'Checked the air quality and weather'],
  get_hourly_forecast: ['Looking at the forecast for the next few hours', 'Looked at the hourly forecast'],
  get_member_profile: ['Reading the health profile and daily routines', 'Read the health profile and routines'],
  calculate_risk: ['Working out the risk score with the risk engine', 'Worked out the risk score (risk engine)'],
  find_safe_hours: ['Finding the safest hours to be outside', 'Found the safest hours'],
  get_trip_plan: ['Checking the trip plan: stops, altitude and weather', 'Checked the trip plan'],
  find_nearby_hospitals: ['Looking up hospitals nearby', 'Looked up hospitals nearby'],
  search_health_knowledge: ['Searching approved health sources (WHO, CPCB, NDMA…)', 'Searched approved health sources'],
  web_search: ['Checking trusted government and news sites', 'Checked trusted government and news sites'],
  create_calendar_event: ['Suggesting a time for your calendar', 'Suggested a time for your calendar'],
}

const INTENTS = {
  current_risk: 'how risky it is right now',
  best_time: 'the best time to go out',
  why_risk_high: 'why the risk is high',
  trip_question: 'a trip',
  health_guidance: 'health guidance',
  out_of_scope: 'something outside EcoHealth',
}

/** "Environment agent: AQI 90 …" -> "AQI 90 …" (the badge already shows the agent). */
function stripAgent(title, agent) {
  const name = agentInfo(agent).name
  const backendNames = [name, 'Safety & Verification', 'EcoHealth', 'Advisor', 'Assistant writer']
  for (const n of backendNames) {
    if (title?.startsWith(`${n}: `)) return title.slice(n.length + 2)
  }
  return title || ''
}

function capitalise(text) {
  return text ? text[0].toUpperCase() + text.slice(1) : text
}

function toolOf(event) {
  const match = /^tool:\s*(\S+)/.exec(event.detail || '')
  return match ? match[1] : null
}

/** Headline + detail for one event that is not a tool call/result. */
function describe(event) {
  const text = stripAgent(event.title, event.agent)
  switch (event.type) {
    case 'plan': {
      const intent = /intent:? (\w+)/.exec(text)?.[1]
      const order = /plan: (.+)$/.exec(text)?.[1]
      if (/out of scope/.test(text)) return { headline: 'This question is outside what EcoHealth covers', detail: null }
      return {
        headline: intent && INTENTS[intent] ? `Understood the question: it is about ${INTENTS[intent]}` : 'Made a plan',
        detail: order ? `Team for this answer: ${order}` : text,
      }
    }
    case 'handoff':
      return { headline: capitalise(text), detail: event.detail && !event.detail.startsWith('tool:') ? event.detail : null }
    case 'review':
      if (/^approved/.test(text)) return { headline: 'Safety check passed', detail: 'Safe, and every claim has evidence' }
      if (/emergency/.test(text)) return { headline: 'Emergency words found', detail: 'Showing the emergency message instead' }
      if (/^rule filter found (\d+)/.test(text)) {
        const n = Number(/(\d+)/.exec(text)[1])
        return { headline: `Safety check found ${n} problem${n === 1 ? '' : 's'}`, detail: event.detail }
      }
      if (/^rejected/.test(text)) return { headline: 'Safety check rejected it again', detail: event.detail }
      if (/^checked the results/.test(text)) return { headline: capitalise(text), detail: event.detail }
      return { headline: `Safety check: ${text}`, detail: event.detail }
    case 'revise':
      return { headline: 'Sent back to the writer for one correction', detail: null }
    case 'final':
      return { headline: capitalise(text), detail: null }
    case 'error':
      return { headline: capitalise(text), detail: event.detail }
    case 'tool_result':
      // A result without a matching call: the risk engine run by code ("risk engine levels: …").
      if (/^risk engine levels/.test(text)) {
        return { headline: "Calculated everyone's risk level (fixed rules, not AI)", detail: text.replace(/^risk engine levels:\s*/, 'Levels: ') }
      }
      return { headline: capitalise(text), detail: null }
    default:
      return { headline: capitalise(text), detail: null }
  }
}

/**
 * Fold the event list into steps. A tool_call and its tool_result become ONE step that is
 * "running" until the result arrives. Step: { key, agent, type, tool, headline, detail,
 * status: "running"|"done"|"error", durationMs }.
 */
export function buildSteps(events) {
  const steps = []
  const open = new Map() // `${agent}:${tool}` -> step index (calls waiting for a result)
  for (const event of events) {
    const tool = toolOf(event)
    if (event.type === 'tool_call' && tool) {
      const [running] = TOOLS[tool] || [capitalise(stripAgent(event.title, event.agent))]
      open.set(`${event.agent}:${tool}`, steps.length)
      steps.push({
        key: event.seq, agent: event.agent, type: 'tool', tool, headline: running,
        detail: capitalise(stripAgent(event.title, event.agent)), status: 'running', durationMs: null,
      })
      continue
    }
    if (event.type === 'tool_result' && tool && open.has(`${event.agent}:${tool}`)) {
      const index = open.get(`${event.agent}:${tool}`)
      open.delete(`${event.agent}:${tool}`)
      const failed = /error|failed|unavailable|skipped/i.test(event.title)
      const [, finished] = TOOLS[tool] || [null, steps[index].headline]
      steps[index] = {
        ...steps[index], headline: finished, detail: capitalise(stripAgent(event.title, event.agent)),
        status: failed ? 'error' : 'done', durationMs: event.duration_ms ?? null,
      }
      continue
    }
    const { headline, detail } = describe(event)
    steps.push({
      key: event.seq, agent: event.agent, type: event.type, tool, headline, detail: detail || null,
      status: event.type === 'error' ? 'error' : 'done', durationMs: event.duration_ms ?? null,
    })
  }
  return steps
}

/** Agents in the order they first appear (for the "team" strip). */
export function agentsInOrder(events) {
  const seen = []
  for (const e of events) if (!seen.includes(e.agent)) seen.push(e.agent)
  return seen
}

/** Final run status -> a short plain sentence. */
export const RUN_OUTCOME = {
  done: 'Written by AI and approved by the safety check.',
  fallback: 'The AI part was not available, so this is a safe summary from the risk engine.',
  failed: 'Something went wrong while answering.',
  running: 'Still working. The answer will appear when it is ready.',
}
