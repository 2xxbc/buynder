import { useState, useEffect, useCallback } from 'react'
import { momentDate } from '../components/moment'
import { Link } from 'react-router-dom'
import { apiFetch } from '../config'
import { btn, field, label } from '../components/ui'
import FriendRequests from '../components/FriendRequests'

const dayLabel = iso => momentDate(iso) || ''
const STATE_TEXT = { active: 'Active', expired: 'Expired', off: 'Turned off', 'used up': 'Used up' }

function Friends() {
  const [friends, setFriends] = useState(null)
  const [mine, setMine] = useState({ share_collection: false, share_watchlist: false })
  const [available, setAvailable] = useState(true)
  const [invites, setInvites] = useState([])
  const [days, setDays] = useState(7)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    apiFetch('/friends').then(r => r.json()).then(d => {
      setFriends(d.friends || [])
      setMine(d.mine || { share_collection: false, share_watchlist: false })
      setAvailable(d.available !== false)
    }).catch(() => setFriends([]))
    apiFetch('/invites').then(r => r.json()).then(d => setInvites(d.invites || [])).catch(() => {})
  }, [])
  useEffect(() => { load() }, [load])

  const linkFor = token => `${window.location.origin}/invite/${token}`

  async function createInvite() {
    setBusy(true); setError(''); setNotice('')
    try {
      const res = await apiFetch('/invites', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ days: Number(days) }) })
      const data = await res.json()
      if (!res.ok || !data.success) throw new Error(data.error || "Couldn't make the link.")
      load()
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  async function copy(token) {
    // navigator.clipboard doesn't exist on plain http (the LAN dev address), so fall back to a message
    try { await navigator.clipboard.writeText(linkFor(token)); setNotice('Link copied. Send it to your friend.') }
    catch { setNotice('Select the link and copy it by hand.') }
  }

  async function revoke(id) {
    if (!confirm('Turn this invite link off? People who have not used it yet can no longer join with it.')) return
    await apiFetch(`/invites/${id}/revoke`, { method: 'POST' })
    load()
  }

  async function removeFriend(f) {
    if (!confirm(`Remove ${f.username}? You will both stop seeing each other's cards.`)) return
    await apiFetch(`/friends/${f.id}`, { method: 'DELETE' })
    load()
  }

  async function setShare(next) {
    setMine(next)                     // show the choice at once; undo it if the server says no
    try {
      const res = await apiFetch('/friends/sharing', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(next) })
      if (!res.ok) throw new Error()
      setNotice('Saved.')
    } catch { setNotice("Couldn't save that. Try again."); load() }
  }

  if (friends === null) return <div className="h-48 rounded-panel shimmer" aria-hidden="true" />
  const active = invites.filter(i => i.state === 'active')
  const past = invites.filter(i => i.state !== 'active').slice(0, 5)

  return (
    <>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight mb-6">Friends</h1>
      <p role="status" aria-live="polite" className={notice ? 'mb-4 text-sm text-chalk-soft' : 'sr-only'}>{notice}</p>
      {!available && <p className="mb-4 text-sm text-chalk-soft">Friends is being set up. Check back soon.</p>}

      <FriendRequests onFriendsChanged={load} />

      <section aria-labelledby="friends-list" className="glass rounded-panel p-5 sm:p-6 mb-6">
        <h2 id="friends-list" className="font-semibold mb-4">Your friends</h2>
        {friends.length === 0 ? (
          <p className="text-sm text-chalk-soft">No friends yet. Make an invite link below and send it to someone. When they sign up with it, you are connected.</p>
        ) : (
          <ul className="divide-y divide-chalk/10">
            {friends.map(f => (
              <li key={f.id} className="py-3 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="font-semibold">{f.username}</p>
                  <p className="text-xs text-chalk-soft">
                    Friends since {dayLabel(f.since)}
                    {' · '}{f.shares_collection || f.shares_watchlist ? `shares ${[f.shares_collection && 'collection', f.shares_watchlist && 'watchlist'].filter(Boolean).join(' and ')}` : 'is not sharing anything yet'}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  {(f.shares_collection || f.shares_watchlist) && <Link to={`/friends/${f.id}`} className={btn.secondary}>View</Link>}
                  <button type="button" onClick={() => removeFriend(f)} className={btn.danger} aria-label={`Remove ${f.username}`}>Remove</button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="share-heading" className="glass rounded-panel p-5 sm:p-6 mb-6">
        <h2 id="share-heading" className="font-semibold">What your friends can see</h2>
        <p className="text-sm text-chalk-soft mt-1 mb-4">Both start off. Friends only see card names, sets, conditions, quantities and prices, never what you paid.</p>
        <div className="space-y-3">
          {[['share_collection', 'My collection'], ['share_watchlist', 'My watchlist']].map(([key, text]) => (
            <label key={key} className="flex items-center gap-3 cursor-pointer">
              <input type="checkbox" checked={mine[key]} onChange={e => setShare({ ...mine, [key]: e.target.checked })} className="w-5 h-5 accent-chalk" />
              <span>{text}</span>
            </label>
          ))}
        </div>
      </section>

      <section aria-labelledby="invite-heading" className="glass rounded-panel p-5 sm:p-6">
        <h2 id="invite-heading" className="font-semibold mb-1">Invite a friend</h2>
        <p className="text-sm text-chalk-soft mb-4">Your link works for a limited time and a few people. You can turn it off any time.</p>
        <div className="flex flex-wrap items-end gap-3 mb-4">
          <div>
            <label htmlFor="invite-days" className={label}>Works for</label>
            <select id="invite-days" value={days} onChange={e => setDays(e.target.value)} className={field}>
              <option value={1}>1 day</option><option value={7}>7 days</option><option value={30}>30 days</option>
            </select>
          </div>
          <button type="button" onClick={createInvite} disabled={busy} className={btn.primary}>{busy ? 'Making…' : 'Make an invite link'}</button>
        </div>
        {error && <p role="alert" className="text-sm text-down-bright font-semibold mb-3">{error}</p>}
        {active.length === 0 && <p className="text-sm text-chalk-soft">You have no active invite links.</p>}
        <ul className="space-y-3">
          {active.map(i => (
            <li key={i.id} className="rounded-chip bg-chalk/[0.06] p-3">
              <label htmlFor={`invite-${i.id}`} className="sr-only">Invite link</label>
              <input id={`invite-${i.id}`} readOnly value={linkFor(i.token)} onFocus={e => e.target.select()} className={field} />
              <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-chalk-soft">
                <span>{i.uses} of {i.max_uses} used · expires {dayLabel(i.expires_at)}</span>
                <span className="flex items-center gap-3">
                  <button type="button" onClick={() => copy(i.token)} className="font-semibold text-chalk underline underline-offset-2">Copy link</button>
                  <button type="button" onClick={() => revoke(i.id)} className="font-semibold text-down-bright underline underline-offset-2">Turn off</button>
                </span>
              </div>
            </li>
          ))}
        </ul>
        {past.length > 0 && (
          <p className="mt-4 text-xs text-chalk-soft">
            Earlier links: {past.map(i => `${STATE_TEXT[i.state]} (${i.uses} joined)`).join(', ')}
          </p>
        )}
      </section>
    </>
  )
}

export default Friends
