import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import AuthShell from '../components/AuthShell'
import { apiFetch } from '../config'
import { btn, field, label } from '../components/ui'

// Step 2: the link in the email brings you here with ?token=...; choose a new password (same rules as signup).
function ResetPassword() {
  const token = (useSearchParams()[0].get('token') || '').trim()
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setError('')
    if (password.length < 8) { setError('Password must be at least 8 characters'); return }
    if (password !== again) { setError("The two passwords don't match."); return }
    setBusy(true)
    try {
      const res = await apiFetch('/reset-password', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token, password }),
      })
      const data = await res.json().catch(() => ({}))
      if (res.ok && data.success) setDone(true)
      else if (res.status === 429) setError('Too many tries. Please wait a while and try again.')
      else setError(data.error || 'Something went wrong. Please try again, or ask for a new link.')
    } catch {
      setError("That didn't go through. Check your connection and try again.")
    } finally {
      setBusy(false)
    }
  }

  if (done) {
    return (
      <AuthShell title="Password changed" subtitle="You can log in with your new password now."
        footer={<Link to="/login" className="inline-block py-2 font-semibold text-chalk underline underline-offset-4">Go to log in</Link>}>
        <Link to="/login" className={`${btn.primary} w-full block text-center`}>Log in</Link>
      </AuthShell>
    )
  }

  if (!token) {
    return (
      <AuthShell title="This link doesn't work" subtitle="It's missing its secret code, or it was cut off."
        footer={<Link to="/login" className="inline-block py-2 font-semibold text-chalk underline underline-offset-4">Back to log in</Link>}>
        <Link to="/forgot-password" className={`${btn.primary} w-full block text-center`}>Ask for a new link</Link>
      </AuthShell>
    )
  }

  return (
    <AuthShell title="Choose a new password" subtitle="Pick something you don't use anywhere else." error={error}
      footer={<>Link not working? <Link to="/forgot-password" className="inline-block py-2 font-semibold text-chalk underline underline-offset-4">Ask for a new one</Link></>}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label htmlFor="reset-password" className={label}>New password</label>
          <input id="reset-password" className={field} type="password" autoComplete="new-password" aria-describedby="reset-hint"
            maxLength={72} value={password} onChange={e => setPassword(e.target.value)} placeholder="Create a password" />
          <p id="reset-hint" className="text-xs text-chalk-soft mt-1.5">8 to 72 characters</p>
        </div>
        <div>
          <label htmlFor="reset-again" className={label}>Type it again</label>
          <input id="reset-again" className={field} type="password" autoComplete="new-password"
            maxLength={72} value={again} onChange={e => setAgain(e.target.value)} placeholder="Same password" />
        </div>
        <button type="submit" disabled={busy} className={`${btn.primary} w-full mt-2`}>
          {busy ? 'Saving…' : 'Change password'}
        </button>
      </form>
    </AuthShell>
  )
}

export default ResetPassword
