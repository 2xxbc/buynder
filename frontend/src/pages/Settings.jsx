import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../AuthContext'
import { apiFetch } from '../config'
import Modal from '../components/Modal'
import { btn, field, label } from '../components/ui'
import EmailStatus from '../components/EmailStatus'
import PasswordPanel from '../components/PasswordPanel'

const DELETES = ['Your watchlist', 'Your collection and sold history', 'Your trades', 'Your share links (and who opened them)',
  'Your price alerts and alert settings', 'Your email confirmation and the devices we remember for new-login emails', 'Your linked Discord account, if any', 'Your account (username, email, password, last active time)']

function Settings() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  function close() {
    setOpen(false)
    setPassword('')
    setConfirm('')
    setError('')
  }

  async function deleteAccount(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const res = await apiFetch('/delete-account', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password, confirm }),
      })
      const data = await res.json()
      if (!res.ok || !data.success) {
        setError(data.error || 'Could not delete your account. Please try again.')
        return
      }
      // The server already logged us out; this clears the local "logged in" state too
      await logout().catch(() => {})
      navigate('/goodbye', { replace: true })
    } catch {
      setError('Could not reach the server. Nothing was deleted. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Settings</h1>

      <section className="glass rounded-panel p-6 sm:p-8 mt-6 max-w-2xl">
        <h2 className="font-display text-xl font-semibold">Your account</h2>
        <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
          <dt className="text-chalk-soft">Username</dt><dd className="font-semibold break-all">{user.username}</dd>
          <dt className="text-chalk-soft">Email</dt><dd className="font-semibold break-all">{user.email}</dd>
        </dl>
        <EmailStatus />
        <p className="text-sm text-chalk-soft mt-5">
          How we handle your data: <Link to="/privacy" className="underline underline-offset-4 hover:text-chalk">Privacy</Link>,{' '}
          <Link to="/terms" className="underline underline-offset-4 hover:text-chalk">Terms</Link>.
        </p>
      </section>

      <PasswordPanel />

      <section className="rounded-panel border border-down-bright/30 bg-chalk/[0.04] p-6 sm:p-8 mt-6 max-w-2xl" aria-labelledby="danger-title">
        <h2 id="danger-title" className="font-display text-xl font-semibold text-down-bright">Delete my account</h2>
        <p className="mt-2">This permanently deletes:</p>
        <ul className="list-disc pl-5 mt-2 space-y-1">{DELETES.map(d => <li key={d}>{d}</li>)}</ul>
        <p className="text-sm text-chalk-soft mt-3">It can't be undone. Copies disappear from the nightly backups within 14 days.</p>
        <button type="button" onClick={() => setOpen(true)}
          className="mt-5 inline-flex items-center justify-center rounded-full border border-down-bright text-down-bright font-semibold px-5 py-3 hover:bg-down-bright hover:text-stage transition-colors">
          Delete my account…
        </button>
      </section>

      {open && (
        <Modal title="Delete your account?" subtitle="Everything listed on the Settings page is deleted right away." onClose={busy ? () => {} : close}>
          <form onSubmit={deleteAccount} className="mt-5 space-y-4">
            <div>
              <label htmlFor="del-password" className={label}>Your password</label>
              <input id="del-password" type="password" autoComplete="current-password" required
                value={password} onChange={e => setPassword(e.target.value)} className={field} />
            </div>
            <div>
              <label htmlFor="del-confirm" className={label}>Type DELETE to confirm</label>
              <input id="del-confirm" type="text" autoComplete="off" autoCapitalize="characters" spellCheck="false" required
                value={confirm} onChange={e => setConfirm(e.target.value)} className={field} />
            </div>
            {error && <p role="alert" className="text-sm font-semibold text-down-bright">{error}</p>}
            <div className="flex flex-col-reverse sm:flex-row gap-3 pt-1">
              <button type="button" onClick={close} disabled={busy} className={`${btn.secondary} flex-1`}>Keep my account</button>
              <button type="submit" disabled={busy || confirm.trim() !== 'DELETE' || !password}
                className="flex-1 inline-flex items-center justify-center rounded-full bg-down-bright text-stage font-semibold px-5 py-3 hover:bg-down-bright/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors">
                {busy ? 'Deleting…' : 'Delete everything'}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  )
}

export default Settings
