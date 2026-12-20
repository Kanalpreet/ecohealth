import { conditionLabel } from './family'

/* Helpers for the per-traveller packing view (components/trips/PersonalizedPacking.jsx). */

export const personalKey = (item, memberId) => `${item}::${memberId}`

/** Shared items vs personal ones; older plans without checklist_details fall back to the flat list. */
export function splitChecklist(plan) {
  const details = plan.checklist_details
  if (!details?.length) {
    return { shared: plan.packing_checklist.map((item) => ({ item, reasons: [], category: 'base' })), personal: [] }
  }
  return {
    shared: details.filter((d) => !d.member_ids?.length),
    personal: details.filter((d) => d.member_ids?.length),
  }
}

function lowerLabel(label) {
  // "Asthma" -> "asthma", but keep acronyms ("COPD").
  return label === label.toUpperCase() ? label : label.toLowerCase()
}

function joinWords(words) {
  if (words.length <= 1) return words[0] || ''
  return `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}`
}

/**
 * "because of nisha's asthma": for condition items, the member's own conditions that the
 * backend reason names ("asthma or COPD"); for "a traveller with a health condition" (the
 * regular-medicines item) all of the member's conditions. Other items show the backend reason.
 */
export function becauseOf(detail, member, name) {
  const conditions = (member?.conditions || []).filter((c) => c && c !== 'none').map((c) => lowerLabel(conditionLabel(c)))
  if (detail.category === 'condition' && conditions.length) {
    const reasonText = detail.reasons.join(' ').toLowerCase()
    const named = conditions.filter((c) => reasonText.includes(c.toLowerCase()))
    return `because of ${name}'s ${joinWords(named.length ? named : conditions)}`
  }
  return detail.reasons.length ? `because of ${detail.reasons.join('; ')}` : null
}
