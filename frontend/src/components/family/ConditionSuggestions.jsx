import { Check, Sparkles, X } from 'lucide-react'
import { useAcceptSuggestions } from '../../hooks/useFamily'
import { useToast } from '../../hooks/useToast'
import { Button } from '../ui/Button'

/**
 * Shown after saving a member when the backend found possible conditions in their
 * "Other health information" (member.condition_suggestions: [{ code, label, reason }]).
 * Confirm adds them (POST /members/{id}/condition-suggestions/accept); Dismiss just hides this.
 * onDone(updatedMember | null) is called either way.
 */
export function ConditionSuggestions({ member, onDone }) {
  const { toast } = useToast()
  const accept = useAcceptSuggestions()
  const suggestions = member?.condition_suggestions || []
  if (!suggestions.length) return null

  async function confirm() {
    try {
      const updated = await accept.mutateAsync({ memberId: member.id, codes: suggestions.map((s) => s.code) })
      toast({ tone: 'success', title: 'Conditions added', description: `${member.name}'s profile was updated.` })
      onDone(updated || null)
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't add the conditions", description: error.message })
    }
  }

  return (
    <section aria-labelledby="suggest-title" className="rounded-card bg-brand-soft p-4 ring-1 ring-mint ring-inset">
      <h3 id="suggest-title" className="flex items-center gap-2 font-bold text-brand-hover">
        <Sparkles aria-hidden="true" size={18} />
        We think these may be affected by climate:
      </h3>
      <ul className="mt-2 flex flex-col gap-1.5 text-sm text-ink">
        {suggestions.map((s) => (
          <li key={s.code}>
            <span className="font-semibold">{s.label}</span>
            {s.reason && <span className="text-muted"> · {s.reason}</span>}
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-muted">Only confirm what is true; this is not a diagnosis.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button icon={Check} onClick={confirm} loading={accept.isPending}>
          Confirm
        </Button>
        <Button variant="secondary" icon={X} onClick={() => onDone(null)} disabled={accept.isPending}>
          Dismiss
        </Button>
      </div>
    </section>
  )
}
