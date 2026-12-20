import { useEffect, useRef, useState } from 'react'
import { Trash2 } from 'lucide-react'
import { useMemberMutations } from '../../hooks/useFamily'
import { useToast } from '../../hooks/useToast'
import { Button } from '../ui/Button'
import { Drawer } from '../ui/Drawer'
import { ConfirmDialog } from '../ui/Modal'
import { ConditionSuggestions } from './ConditionSuggestions'
import { MemberForm } from './MemberForm'
import { RoutineEditor } from './RoutineEditor'

/**
 * Side panel (bottom sheet on mobile) to add or edit a member and their routines.
 * `member` null = add mode. After adding, the panel switches to edit mode for the new
 * member so routines can be added straight away. After a save, any condition suggestions
 * the backend found in "Other health information" are offered (Confirm / Dismiss).
 * The user's own "self" member can't be removed.
 */
export function MemberDrawer({ open, member, focus, onClose }) {
  const { toast } = useToast()
  const m = useMemberMutations()
  const [created, setCreated] = useState(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [suggestFor, setSuggestFor] = useState(null) // saved member with condition_suggestions
  const current = member || created
  const routinesRef = useRef(null)

  // Opened from a card's "Add one" (routines) link: jump past the details form to Routines.
  useEffect(() => {
    if (!open || focus !== 'routines') return undefined
    // Scroll only the drawer's own scroll area (scrollIntoView also moved its header away).
    // Runs after the open animation, and jumps instantly: a smooth scroll was cut short
    // on the mobile bottom sheet while it was still sliding up.
    const t = setTimeout(() => {
      const el = routinesRef.current
      let box = el?.parentElement
      while (box && !/(auto|scroll)/.test(getComputedStyle(box).overflowY)) box = box.parentElement
      if (el && box) box.scrollTo({ top: el.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop - 16 })
    }, 450)
    return () => clearTimeout(t)
  }, [open, focus])

  function close() {
    setCreated(null)
    setConfirmDelete(false)
    setSuggestFor(null)
    onClose()
  }

  async function save(body) {
    let saved
    if (current) {
      saved = await m.update.mutateAsync({ id: current.id, changes: body })
      if (created) setCreated(saved)
      toast({ tone: 'success', title: 'Member saved' })
    } else {
      saved = await m.create.mutateAsync(body)
      setCreated(saved)
      toast({ tone: 'success', title: `${saved.name} added`, description: 'You can add their routines now.' })
    }
    setSuggestFor(saved?.condition_suggestions?.length ? saved : null)
  }

  async function remove() {
    try {
      await m.remove.mutateAsync(current.id)
      toast({ tone: 'success', title: `${current.name} removed` })
      close()
    } catch (error) {
      toast({ tone: 'error', title: "Couldn't remove the member", description: error.message })
      setConfirmDelete(false)
    }
  }

  return (
    <Drawer
      open={open}
      onClose={close}
      title={current?.is_self ? 'Edit your profile' : current ? `Edit ${current.name}` : 'Add family member'}
      description={current ? 'Update their details and daily routines.' : 'Age and health conditions shape their personal risk.'}
    >
      <div className="flex flex-col gap-8">
        {suggestFor && (
          <ConditionSuggestions
            member={suggestFor}
            onDone={(updated) => {
              setSuggestFor(null)
              if (updated && created) setCreated(updated)
            }}
          />
        )}
        <MemberForm
          key={current ? `${current.id}-${current.updated_at || ''}` : 'new'} // remount after a save or accepted suggestions
          member={current}
          onSubmit={save}
          submitLabel={current ? 'Save changes' : 'Add member'}
        />

        {current && (
          <>
            <div ref={routinesRef} className="scroll-mt-4 border-t border-line pt-6">
              <RoutineEditor memberId={current.id} memberName={current.name} />
            </div>
            {!current.is_self && (
              <div className="border-t border-line pt-6">
                <Button variant="secondary" icon={Trash2} onClick={() => setConfirmDelete(true)} className="text-danger">
                  Remove {current.name}
                </Button>
              </div>
            )}
          </>
        )}
      </div>

      <ConfirmDialog
        open={confirmDelete}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={remove}
        loading={m.remove.isPending}
        danger
        title={current ? `Remove ${current.name}?` : 'Remove member?'}
        description="This permanently deletes this family member and all of their routines."
        confirmLabel="Remove member"
      />
    </Drawer>
  )
}
