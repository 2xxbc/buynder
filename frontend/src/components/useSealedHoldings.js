import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from '../config'

// What the person owns in sealed products ({ items, stats }). Empty until it loads, and stays empty when the
// server has no sealed tables yet, so pages can simply hide the section.
export default function useSealedHoldings() {
  const [data, setData] = useState({ items: [], stats: null })
  const [reloadKey, setReloadKey] = useState(0)
  useEffect(() => {
    let live = true
    apiFetch('/sealed/holdings')
      .then(r => (r.ok ? r.json() : { items: [], stats: null }))
      .then(d => { if (live) setData({ items: d.items || [], stats: d.stats || null }) })
      .catch(() => {})
    return () => { live = false }
  }, [reloadKey])
  const reload = useCallback(() => setReloadKey(k => k + 1), [])
  return { ...data, reload }
}
