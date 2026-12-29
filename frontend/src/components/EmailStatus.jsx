import { useEffect, useState } from 'react'
import { apiFetch } from '../config'
import { btn } from './ui'

// Settings: is this account's email confirmed? Shown only once the site can tell (database change 018 made) and either the address is confirmed
// or emails can really be sent: with no email key set there is nothing to offer, so nothing is shown. Not confirming blocks nothing.
export default function EmailStatus() {
  const [info, setInfo] = useState(null)        // { confirmed: true|false|null, sending: bool }
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [problem, setProblem] = useState('')

  useEffect(() => {
    let live = true
    apiFetch('/me').then(r => r.json()).then(d => {
      if (live && d.user) setInfo({ confirmed: d.user.email_confirmed ?? null, sending: !!d.user.email_sending })
    }).catch(() => {})
    return () => { live = false }
  }, [])

  async function again() {
    setBusy(true); setMessage(''); setProblem('')
    try {
      const res = await apiFetch('/resend-confirmation', { method: 'POST' })
      const data = await res.json().catch(() => ({}))
      if (res.ok) {
        setMessage(data.message || 'We sent the link.')
        if (data.confirmed) setInfo(i => ({ ...i, confirmed: true }))
      } else if (res.status === 429) setProblem(data.error || 'Please wait a while and try again.')
      else setProblem(data.error || 'Could not send the email. Please try again.')
    } catch {
      setProblem("That didn't go through. Check your connection and try again.")
    } finally {
      setBusy(false)
    }
  }

  if (!info || info.confirmed == null || (!info.confirmed && !info.sending)) return null
  return (
    <div className="mt-4" data-testid="email-status">
      {info.confirmed ? (
        <p className="font-semibold text-up-bright">Email confirmed</p>
      ) : (
        <>
          <p className="font-semibold">Email not confirmed</p>
          <p className="text-sm text-chalk-soft mt-1">Confirm this address is yours and we can email you when a new device logs in. It's optional.</p>
          <button type="button" onClick={again} disabled={busy} className={`${btn.secondary} mt-3`}>{busy ? 'Sending…' : 'Send the link'}</button>
        </>
      )}
      <p role="status" className="text-sm text-chalk-soft mt-2 empty:hidden">{message}</p>
      {problem && <p role="alert" className="text-sm font-semibold text-down-bright mt-2">{problem}</p>}
    </div>
  )
}
