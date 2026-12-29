import { useState, useEffect, useCallback, useRef } from 'react'
import { apiFetch } from '../config'
import { momentDate } from './moment'
import { REQUESTS_CHANGED } from './useFriendRequests'
import { btn, field, label } from './ui'

const link = 'inline-block py-2 px-1 text-sm font-semibold underline underline-offset-4'

// Friend requests by username, on the Friends page. Shows nothing until the server says it is available.
export default function FriendRequests({ onFriendsChanged }) {
  const [data, setData] = useState(null)
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const status = useRef(null)

  const load = useCallback(() => apiFetch('/friend-requests').then(r => r.json())
    .then(d => { if (d.available !== undefined) setData(d) }).catch(() => {}), [])
  useEffect(() => { load() }, [load])

  // One button press. Afterwards the lists are loaded again, whatever happened (the other person may have acted first).
  async function call(path, options, done) {
    setBusy(true); setError(''); setNotice('')
    try {
      const res = await apiFetch(path, options)
      const d = await res.json()
      if (!res.ok || !d.success) throw new Error(d.error || "Couldn't do that. Try again.")
      done(d)
    } catch (e) {
      setError(e.message)
    }
    await load()
    window.dispatchEvent(new Event(REQUESTS_CHANGED))
    onFriendsChanged()
    setBusy(false)
  }

  // The pressed button usually disappears, so keyboard focus moves to the line that says what happened
  const answered = text => { setNotice(text); status.current?.focus() }
  const answer = (r, action, text) => call(`/friend-requests/${r.id}/${action}`, { method: 'POST' }, () => answered(text))

  function send(e) {
    e.preventDefault()
    if (!name.trim()) { setError('Type a username.'); return }
    call('/friend-requests', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: name }) },
      d => { setName(''); setNotice(d.message) })
  }

  function block(r) {
    if (!confirm(`Block ${r.username}? You won't see requests from them. They are not told. You can unblock them here.`)) return
    answer(r, 'block', `Blocked ${r.username}.`)
  }

  if (!data?.available) return null
  const { incoming, outgoing, blocked } = data

  return (
    <>
      <p ref={status} tabIndex={-1} role="status" aria-live="polite" className={notice ? 'mb-4 text-sm font-semibold' : 'sr-only'}>{notice}</p>

      {incoming.length > 0 && (
        <section aria-labelledby="requests-in" className="glass rounded-panel p-5 sm:p-6 mb-6">
          <h2 id="requests-in" className="font-semibold mb-1">Friend requests</h2>
          <p className="text-sm text-chalk-soft mb-3">If you accept, they still see nothing of yours until you turn sharing on below.</p>
          <ul className="divide-y divide-chalk/10">
            {incoming.map(r => (
              <li key={r.id} className="py-3 flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-semibold break-all">{r.username}</p>
                  <p className="text-xs text-chalk-soft">Sent {momentDate(r.sent)}</p>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <button type="button" disabled={busy} onClick={() => answer(r, 'accept', `You and ${r.username} are now friends.`)} className={btn.primary} aria-label={`Accept ${r.username}`}>Accept</button>
                  <button type="button" disabled={busy} onClick={() => answer(r, 'decline', 'Request removed. They are not told.')} className={btn.secondary} aria-label={`No thanks to ${r.username}`}>No thanks</button>
                  <button type="button" disabled={busy} onClick={() => block(r)} className={btn.danger} aria-label={`Block ${r.username}`}>Block</button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-labelledby="add-heading" className="glass rounded-panel p-5 sm:p-6 mb-6">
        <h2 id="add-heading" className="font-semibold mb-3">Add by username</h2>
        <form onSubmit={send} className="flex flex-wrap items-end gap-3">
          <div className="grow min-w-0 basis-52">
            <label htmlFor="add-username" className={label}>Their exact username</label>
            <input id="add-username" className={field} value={name} onChange={e => setName(e.target.value)} maxLength={50}
              autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false} />
          </div>
          <button type="submit" disabled={busy} className={btn.primary}>Send request</button>
        </form>
        {error && <p role="alert" className="text-sm text-down-bright font-semibold mt-3">{error}</p>}

        {outgoing.length > 0 && (
          <div className="mt-5">
            <h3 className="text-sm font-semibold">Requests you sent</h3>
            <p className="text-xs text-chalk-soft mt-1">A request stays here for 30 days. If it isn't accepted by then, it drops off.</p>
            <ul className="divide-y divide-chalk/10">
              {outgoing.map(r => (
                <li key={r.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-semibold break-all">{r.username}</p>
                    <p className="text-xs text-chalk-soft">Sent {momentDate(r.sent)}, not accepted yet</p>
                  </div>
                  <button type="button" disabled={busy} onClick={() => answer(r, 'cancel', `Cancelled your request to ${r.username}.`)} className={link} aria-label={`Cancel request to ${r.username}`}>Cancel</button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {blocked.length > 0 && (
          <div className="mt-5">
            <h3 className="text-sm font-semibold">Blocked</h3>
            <ul className="divide-y divide-chalk/10">
              {blocked.map(b => (
                <li key={b.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
                  <p className="min-w-0 break-all">{b.username}</p>
                  <button type="button" disabled={busy} onClick={() => call(`/friend-blocks/${b.id}`, { method: 'DELETE' }, () => answered(`Unblocked ${b.username}.`))} className={link} aria-label={`Unblock ${b.username}`}>Unblock</button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>
    </>
  )
}
