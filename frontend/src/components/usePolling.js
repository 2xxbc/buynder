import { useEffect, useRef } from 'react'

// Runs `fn` when the page comes back into view, and about every `every` ms while the page is VISIBLE and `active` is true (so a hidden tab sends nothing).
// Never two runs at once, and the interval is long enough to stay far inside the server's rate limits. `fn` may change on every render: the latest one is used.
export function usePolling(fn, active, every = 30000) {
  const latest = useRef(fn)
  useEffect(() => { latest.current = fn })
  useEffect(() => {
    let busy = false
    let timer = null
    const run = async () => {
      if (busy || document.visibilityState !== 'visible') return
      busy = true
      try { await latest.current() } catch { /* the next check tries again */ } finally { busy = false }
    }
    const stop = () => { if (timer) { clearInterval(timer); timer = null } }
    const start = () => { if (active && !timer && document.visibilityState === 'visible') timer = setInterval(run, every) }
    const onVisible = () => {
      if (document.visibilityState === 'visible') { if (active) run(); start() } else stop()
    }
    start()
    document.addEventListener('visibilitychange', onVisible)
    return () => { stop(); document.removeEventListener('visibilitychange', onVisible) }
  }, [active, every])
}
