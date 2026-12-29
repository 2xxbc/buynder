import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import AuthShell from '../components/AuthShell'
import { apiFetch } from '../config'
import { btn } from '../components/ui'

// The link in the welcome email brings you here with ?token=... . Opening the page only LOOKS at the link (mail scanners open links by themselves);
// the address is confirmed only when the button is pressed (a POST).
function ConfirmEmail() {
  const token = (useSearchParams()[0].get('token') || '').trim()
  const [state, setState] = useState(token ? 'checking' : 'unknown')   // checking | ok | used | expired | unknown | done | failed
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!token) return undefined
    let live = true
    apiFetch(`/confirm-email/status?token=${encodeURIComponent(token)}`)
      .then(r => r.json()).then(d => { if (live) setState(d.state || 'failed') })
      .catch(() => { if (live) setState('failed') })
    return () => { live = false }
  }, [token])

  async function confirm() {
    setBusy(true); setError('')
    try {
      const res = await apiFetch('/confirm-email', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }) })
      const data = await res.json().catch(() => ({}))
      if (res.ok && data.success) setState('done')
      else if (res.status === 429) setError('Too many tries. Please wait a while and try again.')
      else if (data.state && data.state !== 'ok') setState(data.state)
      else setError(data.error || 'Something went wrong. Please try again.')
    } catch {
      setError("That didn't go through. Check your connection and try again.")
    } finally {
      setBusy(false)
    }
  }

  const footer = <Link to="/" className="inline-block py-2 font-semibold text-chalk underline underline-offset-4">Go to Buynder</Link>

  if (state === 'done') {
    return <AuthShell title="Email confirmed" subtitle="Thank you. This address is now confirmed for your Buynder account." footer={footer}>
      <Link to="/settings" className={`${btn.primary} w-full block text-center`}>Open Settings</Link>
    </AuthShell>
  }
  if (state === 'used') {
    return <AuthShell title="Already used" subtitle="This link was already used, or a newer one replaced it. Settings shows whether your email is confirmed." footer={footer}>
      <Link to="/settings" className={`${btn.primary} w-full block text-center`}>Open Settings</Link>
    </AuthShell>
  }
  if (state === 'expired') {
    return <AuthShell title="This link has expired" subtitle="Links work for 3 days. Log in and open Settings to get a new one." footer={footer}>
      <Link to="/login" className={`${btn.primary} w-full block text-center`}>Log in</Link>
    </AuthShell>
  }
  if (state === 'unknown') {
    return <AuthShell title="This link doesn't work" subtitle="It may have been cut off, or it was never ours. Nothing was changed." footer={footer}>
      <Link to="/login" className={`${btn.primary} w-full block text-center`}>Log in</Link>
    </AuthShell>
  }
  if (state === 'failed') {
    return <AuthShell title="Couldn't check this link" subtitle="Check your connection and reload the page." footer={footer}>
      <button type="button" onClick={() => window.location.reload()} className={`${btn.primary} w-full`}>Reload</button>
    </AuthShell>
  }
  return (
    <AuthShell title="Confirm your email" subtitle="Press the button to confirm that this email address is yours." error={error} footer={footer}>
      <button type="button" onClick={confirm} disabled={busy || state === 'checking'} className={`${btn.primary} w-full`}>
        {busy ? 'Confirming…' : 'Confirm my email'}
      </button>
    </AuthShell>
  )
}

export default ConfirmEmail
