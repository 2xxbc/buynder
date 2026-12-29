import { useEffect, useState } from 'react'

// True when Buynder runs as an installed home-screen app (no browser bar, no Back button).
export function isStandalone() {
  if (typeof window === 'undefined') return false
  return window.navigator.standalone === true || (window.matchMedia?.('(display-mode: standalone)').matches ?? false)
}

export function useStandalone() {
  const [standalone, setStandalone] = useState(isStandalone)
  useEffect(() => {
    const mq = window.matchMedia?.('(display-mode: standalone)')
    if (!mq) return undefined
    const on = () => setStandalone(isStandalone())
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [])
  return standalone
}

// iPhone / iPad. iPadOS 13+ says "Macintosh" but has a touch screen.
export function isIOS(ua = window.navigator.userAgent, touchPoints = window.navigator.maxTouchPoints) {
  return /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && touchPoints > 1)
}
export const isAndroid = (ua = window.navigator.userAgent) => /Android/.test(ua)

export const HINT_KEY = 'buynder-app-hint-dismissed'
const QUIET_DAYS = 60

// "No thanks" on the Get-the-app hint is remembered for 60 days, then the hint may come back once.
export function dismissedRecently(storage = window.localStorage, now = Date.now()) {
  try {
    const at = Number(storage.getItem(HINT_KEY))
    return Boolean(at) && now - at < QUIET_DAYS * 86400000
  } catch {
    return false
  }
}
