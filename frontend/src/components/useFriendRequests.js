import { useEffect, useState } from 'react'
import { apiFetch } from '../config'

export const REQUESTS_CHANGED = 'friend-requests-changed'

// How many friend requests are waiting for me: the small number on My cards and the Friends tab. Looked up when the
// page changes, when the tab comes back into view, and after I answer one.
export function useFriendRequestCount(user, pathname) {
  const [count, setCount] = useState(0)
  useEffect(() => {
    if (!user) return
    let live = true
    const load = () => apiFetch('/friend-requests/count').then(r => r.ok ? r.json() : null).then(d => { if (live) setCount(d?.incoming || 0) }).catch(() => {})
    load()
    const onVisible = () => { if (document.visibilityState === 'visible') load() }
    window.addEventListener(REQUESTS_CHANGED, load)
    document.addEventListener('visibilitychange', onVisible)
    return () => { live = false; window.removeEventListener(REQUESTS_CHANGED, load); document.removeEventListener('visibilitychange', onVisible) }
  }, [user, pathname])
  return user ? count : 0
}
