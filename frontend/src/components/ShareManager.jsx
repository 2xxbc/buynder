import { useState, useEffect, useRef } from 'react'
import { momentDateTime } from './moment'
import { apiFetch } from '../config'
import Modal from './Modal'
import { btn, field, label as labelClass } from './ui'
import { copyText, shareUrl, timeLeft } from './share'

// The share link in a read-only box (so it can be copied by hand) + a Copy button
export function LinkCopy({ token }) {
  const [status, setStatus] = useState('') // '' | 'copied' | 'manual'
  const inputRef = useRef(null)
  const url = shareUrl(token)

  async function copy() {
    const ok = await copyText(url)
    if (!ok) inputRef.current?.select()
    setStatus(ok ? 'copied' : 'manual')
    setTimeout(() => setStatus(''), 2500)
  }

  return (
    <div>
      <div className="flex gap-2">
        <input ref={inputRef} type="text" readOnly value={url} aria-label="Share link"
          onFocus={e => e.target.select()}
          className={`${field} text-xs py-2 min-w-0`} />
        <button type="button" onClick={copy}
          className="shrink-0 rounded-full bg-chalk text-stage text-sm font-semibold px-4 hover:bg-chalk/85 transition-colors">
          {status === 'copied' ? 'Copied' : 'Copy'}
        </button>
      </div>
      <p aria-live="polite" className="text-xs text-chalk-soft mt-1 min-h-4">
        {status === 'manual' && 'Copying isn’t available here. The link is selected, so press Ctrl+C (or ⌘C).'}
      </p>
    </div>
  )
}

const when = iso => momentDateTime(iso) || 'never'
const STATE_TEXT = { active: 'Active', off: 'Turned off', expired: 'Expired' }

function ShareManager() {
  const [open, setOpen] = useState(false)
  const [shares, setShares] = useState(null)   // null = still loading
  const [sharesFailed, setSharesFailed] = useState(false)
  const [expires, setExpires] = useState('7d')
  const [days, setDays] = useState(14)
  const [limitViewers, setLimitViewers] = useState(false)
  const [maxViewers, setMaxViewers] = useState(5)
  const [collection, setCollection] = useState(true)
  const [watchlist, setWatchlist] = useState(false)
  const [showPaid, setShowPaid] = useState(false)
  const [label, setLabel] = useState('')
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState('')
  const [who, setWho] = useState({})          // link id -> { viewers, guests } once "Who opened it" is pressed

  useEffect(() => {
    if (open) loadShares()
  }, [open])

  function loadShares() {
    apiFetch('/my-shares')
      .then(res => { if (!res.ok) throw new Error('shares'); return res.json() })
      .then(data => { setShares(data.shares || []); setSharesFailed(false) })
      .catch(() => { setSharesFailed(true); setShares(prev => prev || []) })
  }

  async function createShare() {
    setCreating(true)
    setError('')
    try {
      const res = await apiFetch('/create-share', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          label, expires, days: Number(days), max_viewers: limitViewers ? Number(maxViewers) : null,
          include_collection: collection, include_watchlist: watchlist, show_paid: showPaid,
        }),
      })
      const data = await res.json()
      if (data.success) { setLabel(''); loadShares() } else setError(data.error || "Couldn't create the link.")
    } catch { setError("Couldn't reach the server. Try again.") } finally { setCreating(false) }
  }

  function revokeShare(id) {
    if (!confirm('Turn off this share link? The person will lose access.')) return
    apiFetch(`/revoke-share/${id}`, { method: 'POST' }).then(() => loadShares())
  }

  function showWho(id) {
    apiFetch(`/share-viewers/${id}`).then(r => r.json()).then(d => setWho(w => ({ ...w, [id]: d }))).catch(() => {})
  }

  const active = (shares || []).filter(s => s.state === 'active')
  const past = (shares || []).filter(s => s.state !== 'active').slice(0, 5)

  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className={`${btn.secondary} py-2.5`}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-4 h-4" aria-hidden="true">
          <path d="M4 12v7a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-7" /><path d="M16 6l-4-4-4 4" /><path d="M12 2v13" />
        </svg>
        Share
      </button>

      {open && (
        <Modal wide title="Share with a link" onClose={() => setOpen(false)}
          subtitle="Make a view-only link. Anyone with it can watch your cards update live, even without an account, until it stops working.">
          <div className="glass rounded-[20px] p-4">
            <fieldset className="mb-3">
              <legend className={labelClass}>What to share</legend>
              <label className="flex items-center gap-2 py-1"><input type="checkbox" checked={collection} onChange={e => setCollection(e.target.checked)} className="w-5 h-5 accent-chalk" /> My collection</label>
              <label className="flex items-center gap-2 py-1"><input type="checkbox" checked={watchlist} onChange={e => setWatchlist(e.target.checked)} className="w-5 h-5 accent-chalk" /> My watchlist</label>
              {collection && (
                <label className="flex items-center gap-2 py-1 text-sm text-chalk-soft"><input type="checkbox" checked={showPaid} onChange={e => setShowPaid(e.target.checked)} className="w-5 h-5 accent-chalk" /> Show what I paid (off: prices paid stay private)</label>
              )}
            </fieldset>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-3">
              <div>
                <label htmlFor="share-expires" className={labelClass}>Stops working after</label>
                <select id="share-expires" value={expires} onChange={e => setExpires(e.target.value)} className={field}>
                  <option value="1d">1 day</option><option value="7d">7 days</option><option value="30d">30 days</option>
                  <option value="custom">A number of days I choose</option><option value="never">No limit (until I turn it off)</option>
                </select>
                {expires === 'custom' && (
                  <input type="number" min="1" max="365" value={days} onChange={e => setDays(e.target.value)} aria-label="Number of days" className={`${field} mt-2`} />
                )}
              </div>
              <div>
                <label htmlFor="share-label" className={labelClass}>Label (optional)</label>
                <input id="share-label" type="text" value={label} onChange={e => setLabel(e.target.value)} placeholder="For Jake" className={field} />
              </div>
            </div>
            <label className="flex items-center gap-2 mb-2"><input type="checkbox" checked={limitViewers} onChange={e => setLimitViewers(e.target.checked)} className="w-5 h-5 accent-chalk" /> Limit how many different people can open it</label>
            {limitViewers && <input type="number" min="1" max="1000" value={maxViewers} onChange={e => setMaxViewers(e.target.value)} aria-label="Maximum number of different viewers" className={`${field} mb-3`} />}
            {error && <p role="alert" className="text-sm text-down-bright font-semibold mb-2">{error}</p>}
            <button type="button" onClick={createShare} disabled={creating} className={`${btn.primary} w-full mt-1`}>
              {creating ? 'Creating…' : 'Create link'}
            </button>
          </div>

          <h3 className="font-semibold mt-6 mb-2">Your active links</h3>
          {shares === null ? (
            <p className="text-sm text-chalk-soft" role="status">Loading your links…</p>
          ) : sharesFailed && shares.length === 0 ? (
            <p className="text-sm text-chalk-soft" role="alert">Could not load your links. Close this and open it again to retry.</p>
          ) : active.length === 0 ? (
            <p className="text-sm text-chalk-soft">No active links yet.</p>
          ) : (
            <ul className="space-y-3">
              {active.map(s => (
                <li key={s.id} className="rounded-[20px] border border-chalk/10 p-4">
                  <div className="flex items-center justify-between gap-3 mb-1">
                    <span className="text-sm font-semibold truncate">{s.label || 'Untitled link'}</span>
                    <span className="text-xs text-chalk-soft shrink-0">{timeLeft(s.expires_at)}</span>
                  </div>
                  <p className="text-xs text-chalk-soft mb-2">
                    Shares {[s.include_collection && 'collection', s.include_watchlist && 'watchlist'].filter(Boolean).join(' + ')}
                    {s.show_paid ? ', shows price paid' : ''}{s.max_viewers ? ` · up to ${s.max_viewers} people` : ''}
                  </p>
                  <LinkCopy token={s.token} />
                  <p className="text-xs text-chalk-soft mt-1">
                    {s.views} {s.views === 1 ? 'view' : 'views'} by {s.viewers} {s.viewers === 1 ? 'person' : 'people'}
                    {s.guests > 0 && ` (${s.guests} ${s.guests === 1 ? 'guest' : 'guests'})`}
                    {s.first_opened && <> · first opened {when(s.first_opened)}, last {when(s.last_opened)}</>}
                  </p>
                  {who[s.id] && (
                    <ul className="text-xs mt-2 space-y-0.5">
                      {who[s.id].viewers.map(v => <li key={v.username}><span className="font-semibold">{v.username}</span> <span className="text-chalk-soft">· {v.views}× · last {when(v.last_opened)}</span></li>)}
                      {who[s.id].guests.count > 0 && <li><span className="font-semibold">Guests</span> <span className="text-chalk-soft">· {who[s.id].guests.count} people, {who[s.id].guests.views} views</span></li>}
                      {who[s.id].viewers.length === 0 && who[s.id].guests.count === 0 && <li className="text-chalk-soft">Nobody has opened it yet.</li>}
                    </ul>
                  )}
                  <div className="flex items-center gap-4 mt-2">
                    <button type="button" onClick={() => showWho(s.id)} className="text-sm font-semibold underline underline-offset-4">Who opened it</button>
                    <button type="button" onClick={() => revokeShare(s.id)} className={btn.danger}>Revoke</button>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {past.length > 0 && (
            <p className="text-xs text-chalk-soft mt-4">Earlier links: {past.map(s => `${s.label || 'Untitled'} (${STATE_TEXT[s.state]}, ${s.views} views)`).join(', ')}</p>
          )}
        </Modal>
      )}
    </>
  )
}

export default ShareManager
