import { useState } from 'react'
import { loadChecklist, saveChecklist } from '../lib/trips'

/** Ticks saved on this device per trip. Shared items keep their old key (the item text). */
export function useChecklistTicks(tripId) {
  const [ticks, setTicks] = useState(() => loadChecklist(tripId))
  const toggle = (key) => {
    setTicks((current) => {
      const next = { ...current, [key]: !current[key] }
      saveChecklist(tripId, next)
      return next
    })
  }
  return { ticks, toggle }
}
