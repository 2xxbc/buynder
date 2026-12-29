import { asMoment } from './moment'

// Helpers for share links (used by ShareManager and the Shared page)

// Copy text; returns false when the clipboard isn't available (plain http, e.g. a LAN address)
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}

export const shareUrl = token => `${window.location.origin}/shared/${token}`

// The server stores times in UTC without a zone ("2026-12-27T14:00:00"). A browser would read that as LOCAL time, so say it is UTC, in this one place.
export function serverTime(iso) {
  if (!iso) return null
  return asMoment(iso)
}

export function timeLeft(expiresAt, now = Date.now()) {
  if (!expiresAt) return 'No expiry'
  const ms = serverTime(expiresAt).getTime() - now
  if (ms <= 0) return 'Expired'
  const hrs = Math.floor(ms / 3600000)
  const mins = Math.floor((ms % 3600000) / 60000)
  if (hrs >= 48) return `${Math.floor(hrs / 24)} days left`
  return `${hrs}h ${mins}m left`
}
