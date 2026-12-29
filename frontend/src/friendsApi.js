import { apiFetch } from './config'

// After signing up or logging in through someone's invite link: become friends with them.
// Returns the inviter's username, or null if the link no longer works (the person still has their account).
export async function acceptInvite(token) {
  try {
    const res = await apiFetch('/invites/accept', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    })
    const data = await res.json()
    return data.success ? (data.friend || true) : null
  } catch {
    return null
  }
}

// Only a 32-character hex token counts; anything else in ?invite= is ignored
export const cleanToken = raw => (/^[0-9a-f]{32}$/.test(raw || '') ? raw : '')
