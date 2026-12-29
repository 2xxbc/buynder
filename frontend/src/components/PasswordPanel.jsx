import { useState } from 'react'
import { apiFetch } from '../config'
import { btn, field, label } from './ui'

// Settings: change the password, and "Log out all other devices". Both ask for the current password. Changing the password signs every OTHER device
// out and keeps this one. The server also sends a "Your password was changed" email.
async function post(path, body) {
  try {
    const res = await apiFetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    const data = await res.json().catch(() => ({}))
    return { ok: res.ok && data.success, error: data.error || (res.status === 429 ? 'Too many tries. Please wait a while and try again.' : 'Something went wrong. Please try again.') }
  } catch {
    return { ok: false, error: 'Could not reach the server. Nothing was changed.' }
  }
}

export default function PasswordPanel() {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState({ kind: '', text: '' })
  const [otherPw, setOtherPw] = useState('')
  const [otherMsg, setOtherMsg] = useState({ kind: '', text: '' })

  async function change(e) {
    e.preventDefault()
    if (next !== again) { setMsg({ kind: 'error', text: "The two new passwords don't match." }); return }
    setBusy(true); setMsg({ kind: '', text: '' })
    const r = await post('/change-password', { current_password: current, new_password: next })
    setBusy(false)
    if (r.ok) {
      setCurrent(''); setNext(''); setAgain('')
      setMsg({ kind: 'ok', text: 'Your password was changed. Your other devices were logged out. We sent you an email about it.' })
    } else setMsg({ kind: 'error', text: r.error })
  }

  async function others(e) {
    e.preventDefault()
    setBusy(true); setOtherMsg({ kind: '', text: '' })
    const r = await post('/logout-other-devices', { password: otherPw })
    setBusy(false)
    if (r.ok) { setOtherPw(''); setOtherMsg({ kind: 'ok', text: 'Every other device was logged out. This one stays logged in.' }) } else setOtherMsg({ kind: 'error', text: r.error })
  }

  const note = m => m.text && <p role={m.kind === 'error' ? 'alert' : 'status'} className={`text-sm mt-3 ${m.kind === 'error' ? 'text-down-bright' : 'text-up-bright'}`}>{m.text}</p>

  return (
    <section className="glass rounded-panel p-6 sm:p-8 mt-6 max-w-2xl" aria-labelledby="password-h">
      <h2 id="password-h" className="font-display text-xl font-semibold">Password and devices</h2>
      <form onSubmit={change} className="mt-4 space-y-3">
        <div>
          <label htmlFor="pw-current" className={label}>Current password</label>
          <input id="pw-current" className={field} type="password" autoComplete="current-password" value={current} onChange={e => setCurrent(e.target.value)} required />
        </div>
        <div>
          <label htmlFor="pw-new" className={label}>New password</label>
          <input id="pw-new" className={field} type="password" autoComplete="new-password" minLength={8} maxLength={72} value={next} onChange={e => setNext(e.target.value)} required />
          <p className="text-xs text-chalk-soft mt-1">At least 8 characters. Not a very common password, and not your username or email.</p>
        </div>
        <div>
          <label htmlFor="pw-again" className={label}>New password again</label>
          <input id="pw-again" className={field} type="password" autoComplete="new-password" value={again} onChange={e => setAgain(e.target.value)} required />
        </div>
        <button type="submit" disabled={busy} className={btn.primary}>Change password</button>
        {note(msg)}
      </form>

      <form onSubmit={others} className="mt-8 pt-6 border-t border-chalk/10 space-y-3">
        <h3 className="font-semibold">Log out all other devices</h3>
        <p className="text-sm text-chalk-soft">Ends every other login on your account. This device stays logged in.</p>
        <div>
          <label htmlFor="pw-other" className={label}>Your password</label>
          <input id="pw-other" className={field} type="password" autoComplete="current-password" value={otherPw} onChange={e => setOtherPw(e.target.value)} required />
        </div>
        <button type="submit" disabled={busy} className={btn.secondary}>Log out all other devices</button>
        {note(otherMsg)}
      </form>
    </section>
  )
}
