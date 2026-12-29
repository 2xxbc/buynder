import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import AuthShell from '../components/AuthShell'
import { apiFetch } from '../config'
import { btn, field, label } from '../components/ui'

// Step 1 of a password reset: ask for the email. The answer is always the same, so nobody can use this page
// to find out which emails have accounts. While emailing isn't set up yet, the page says so instead.
function ForgotPassword() {
  const [available, setAvailable] = useState(null)   // null = still checking
  const [email, setEmail] = useState('')
  const [done, setDone] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    apiFetch('/password-reset/status')
      .then(r => r.json())
      .then(d => { if (!cancelled) setAvailable(d.available === true) })
      .catch(() => { if (!cancelled) setAvailable(false) })
    return () => { cancelled = true }
  }, [])

  async function handleSubmit(e) {
    e.preventDefault()
    setError('')
    if (!email.includes('@')) { setError('Enter the email address you signed up with.'); return }
    setBusy(true)
    try {
      const res = await apiFetch('/forgot-password', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email }),
      })
      const data = await res.json().catch(() => ({}))
      if (res.status === 429) setError('Too many tries. Please wait a while and try again.')
      else if (res.ok) setDone(data.message)
      else setError(data.error || 'Something went wrong. Please try again in a minute.')
    } catch {
      setError("That didn't go through. Check your connection and try again.")
    } finally {
      setBusy(false)
    }
  }

  const footer = <>Remembered it? <Link to="/login" className="inline-block py-2 font-semibold text-chalk underline underline-offset-4">Log in</Link></>

  if (available === false) {
    return (
      <AuthShell title="Reset your password" subtitle="Password reset isn't available yet." footer={footer}>
        <p className="text-chalk">Emailing a reset link isn't switched on yet. Please contact the site owner and they will help you get back in.</p>
      </AuthShell>
    )
  }

  if (done) {
    return (
      <AuthShell title="Check your email" subtitle={done} footer={footer}>
        <p className="text-chalk-soft text-sm">Nothing arrived after a few minutes? Check your spam folder, then try again.</p>
      </AuthShell>
    )
  }

  return (
    <AuthShell title="Reset your password" subtitle="Enter your email and we'll send you a link to choose a new one." error={error} footer={footer}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label htmlFor="forgot-email" className={label}>Email</label>
          <input id="forgot-email" className={field} type="email" autoComplete="email" inputMode="email"
            value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" />
        </div>
        <button type="submit" disabled={busy || available === null} className={`${btn.primary} w-full mt-2`}>
          {busy ? 'Sending…' : 'Send reset link'}
        </button>
      </form>
    </AuthShell>
  )
}

export default ForgotPassword
