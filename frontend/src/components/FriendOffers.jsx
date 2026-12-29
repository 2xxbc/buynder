import { useState, useEffect, useId, useMemo } from 'react'
import { apiFetch } from '../config'
import CardImage from './CardImage'
import CardSearch from './CardSearch'
import { btn, field, fieldBase, label, money, conditionLabel } from './ui'
import { dayOf } from './moment'
import { localToday } from './niceDate'
import { copyText } from './tradeText'
import MoneyInput from './MoneyInput'
import { readMoney } from './salePrice'

// Tells the tab strip (App.jsx) that the number of open offers may have changed
export const OFFERS_CHANGED = 'trade-offers-changed'
const tell = () => window.dispatchEvent(new Event(OFFERS_CHANGED))

const STATUS = { open: 'Waiting for an answer', accepted: 'Accepted', declined: 'Declined', cancelled: 'Cancelled', closed: 'Closed (no longer friends)' }

// One side of an offer: each card with its small picture (from our own data), name, condition and agreed value
function Side({ items }) {
  if (!items.length) return <p>Nothing</p>
  return (
    <ul className="space-y-1.5">
      {items.map(i => (
        <li key={i.id} className="flex items-center gap-2.5">
          <CardImage src={i.image_url} alt="" className="w-8 shrink-0" />
          <span className="min-w-0 break-words">
            <span className="font-semibold">{i.name}</span>{i.quantity > 1 ? ` ×${i.quantity}` : ''}
            <span className="block text-xs text-chalk-soft">
              {[i.set_name, i.card_condition ? conditionLabel(i.card_condition, i.condition_sign) : 'condition set when it is picked', i.agreed_value != null ? money(i.agreed_value) : null].filter(Boolean).join(', ')}
            </span>
          </span>
        </li>
      ))}
    </ul>
  )
}

function cashText(o) {
  if (o.cash_direction === 'none' || !o.cash_amount) return null
  return `Cash: you ${o.cash_direction === 'paid' ? 'pay' : 'get'} ${money(o.cash_amount)}`
}

function OfferCard({ o, reload }) {
  const [picks, setPicks] = useState({})
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const incoming = o.direction === 'incoming'
  const open = o.status === 'open'

  async function act(path, body) {
    setBusy(true); setMessage('')
    try {
      const res = await apiFetch(`/trade-offers/${o.id}/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) setMessage(data.error || 'That did not work. Nothing moved.')
      else if (path === 'accept') setMessage('')
      if (res.ok || res.status === 409) { reload(); tell() }
    } catch {
      setMessage('Could not reach the server. Nothing moved; try again.')
    } finally {
      setBusy(false)
    }
  }

  const needPick = incoming && open ? o.i_give.filter(i => !i.exact_copy && (i.my_copies || []).length > 1) : []
  const missingPick = needPick.some(i => !picks[i.id])
  const other = o.other.username

  return (
    <li className="glass rounded-panel p-4 sm:p-5" data-testid={`offer-${o.id}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="font-semibold">{incoming ? `${other} sent you an offer` : `Your offer to ${other}`}</p>
        <p className="text-xs text-chalk-soft">{STATUS[o.status] || o.status}, {dayOf(o.created_at)}</p>
      </div>
      <dl className="mt-3 grid gap-2 text-sm">
        <div><dt className="font-semibold text-chalk-soft">You give</dt><dd><Side items={o.i_give} /></dd></div>
        <div><dt className="font-semibold text-chalk-soft">You get</dt><dd><Side items={o.i_get} /></dd></div>
        {cashText(o) && <div><dd>{cashText(o)}</dd></div>}
        {o.notes && <div><dd className="italic break-words text-chalk-soft">{o.notes}</dd></div>}
      </dl>
      {needPick.map(i => (
        <div key={i.id} className="mt-3">
          <label className="block text-xs font-semibold text-chalk-soft mb-1" htmlFor={`pick-${o.id}-${i.id}`}>Which copy of {i.name} do you give?</label>
          <select id={`pick-${o.id}-${i.id}`} value={picks[i.id] || ''} onChange={e => setPicks({ ...picks, [i.id]: e.target.value })} className={`${fieldBase} w-full text-sm`}>
            <option value="">Pick a copy…</option>
            {i.my_copies.map(c => <option key={c.collection_id} value={c.collection_id}>{copyText(c)}</option>)}
          </select>
        </div>
      ))}
      {open && (
        <div className="mt-4 flex flex-wrap gap-2">
          {incoming ? (
            <>
              <button type="button" disabled={busy || missingPick} className={`${btn.primary} py-2.5`} data-testid="accept"
                onClick={() => act('accept', { picks, local_day: localToday() })}>{busy ? 'Working…' : 'Accept'}</button>
              <button type="button" disabled={busy} className={`${btn.secondary} py-2.5`} data-testid="decline" onClick={() => act('decline')}>Decline</button>
            </>
          ) : (
            <button type="button" disabled={busy} className={`${btn.secondary} py-2.5`} data-testid="cancel" onClick={() => act('cancel')}>Cancel offer</button>
          )}
        </div>
      )}
      {open && incoming && <p className="mt-2 text-xs text-chalk-soft">Nothing moves until you accept. If a card is no longer there, nothing moves and we tell you which one.</p>}
      <p role="alert" className="mt-2 text-sm text-down-bright empty:hidden">{message}</p>
    </li>
  )
}

// Offers waiting for an answer first, then the last month's answered ones
export function OffersPanel({ offers, reload }) {
  if (!offers.length) return null
  const open = offers.filter(o => o.status === 'open')
  const done = offers.filter(o => o.status !== 'open')
  return (
    <section aria-labelledby="offers-heading" className="mb-10">
      <h2 id="offers-heading" className="font-display text-xl font-semibold mb-4">Offers with friends</h2>
      {open.length > 0 && <ul className="space-y-4">{open.map(o => <OfferCard key={o.id} o={o} reload={reload} />)}</ul>}
      {done.length > 0 && (
        <details className="mt-4">
          <summary className="cursor-pointer text-sm font-semibold text-chalk-soft">Answered offers ({done.length})</summary>
          <ul className="space-y-4 mt-3">{done.map(o => <OfferCard key={o.id} o={o} reload={reload} />)}</ul>
        </details>
      )}
    </section>
  )
}

// A filterable list of copies (mine or a friend's) to pick one from
function CopyList({ rows, onPick, showPaid, title }) {
  const [q, setQ] = useState('')
  const id = useId()
  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean)
    return rows.filter(r => words.every(w => `${r.name} ${r.set_name || ''}`.toLowerCase().includes(w))).slice(0, 40)
  }, [rows, q])
  return (
    <div>
      <label htmlFor={id} className="sr-only">Filter {title}</label>
      <input id={id} type="text" value={q} onChange={e => setQ(e.target.value)} placeholder={`Filter ${title}…`} autoComplete="off" className={`${field} text-sm`} />
      <ul className="mt-2 max-h-56 overflow-y-auto rounded-[14px] bg-chalk/[0.06] p-1">
        {rows.length === 0 && <li className="text-sm text-chalk-soft p-2">Nothing to pick from.</li>}
        {shown.map(r => (
          <li key={r.collection_id}>
            <button type="button" onClick={() => onPick(r)} className="w-full text-left px-2 py-1.5 rounded-[10px] hover:bg-chalk/10 flex items-center gap-2.5">
              <CardImage src={r.image_url || r.image} alt="" className="w-7" />
              <span className="flex-1 min-w-0">
                <span className="block text-sm font-semibold truncate">{r.name}</span>
                <span className="block text-xs text-chalk-soft truncate">{copyText({ ...r, quantity: r.quantity }, { showPaid })}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Lines({ lines, setLines, title }) {
  const set = (i, patch) => setLines(lines.map((l, k) => k === i ? { ...l, ...patch } : l))
  return (
    <ul className="mt-3 space-y-2" aria-label={`${title}, chosen`}>
      {lines.length === 0 && <li className="text-sm text-chalk-soft">No cards added yet.</li>}
      {lines.map((l, i) => (
        <li key={i} className="@container bg-chalk/[0.06] rounded-[14px] p-2">
          {/* picture | name | x on the first row; the two number boxes sit under the name, and all in one row when the box is wide */}
          <div className="grid items-center gap-x-2 gap-y-2 grid-cols-[2rem_minmax(0,1fr)_2rem] @min-[22rem]:grid-cols-[2rem_minmax(0,1fr)_4.5rem_5.5rem_2rem]">
            <CardImage src={l.image_url} alt="" className="w-8" />
            <div className="min-w-0">
              <p className="text-sm font-semibold break-words">{l.name}</p>
              <p className="text-xs text-chalk-soft">{l.exact ? copyText(l, { showPaid: Boolean(l.mine) }) : 'Your friend picks the copy'}</p>
            </div>
            <div className="col-start-2 col-span-2 row-start-2 flex gap-2 @min-[22rem]:contents">
              <input type="number" inputMode="numeric" min="1" max={l.max || 99} step="1" value={l.quantity} aria-label={`How many of ${l.name}`}
                onChange={e => set(i, { quantity: e.target.value })}
                className={`${fieldBase} min-w-0 w-20 text-sm px-2 py-1.5 @min-[22rem]:w-full @min-[22rem]:col-start-3 @min-[22rem]:row-start-1`} />
              <MoneyInput note={false} placeholder="Value $" value={l.agreed_value} word="value" aria-label={`Agreed value for ${l.name}`}
                onChange={e => set(i, { agreed_value: e.target.value })}
                className={`${fieldBase} min-w-0 flex-1 text-sm px-2 py-1.5 @min-[22rem]:w-full @min-[22rem]:col-start-4 @min-[22rem]:row-start-1`} />
            </div>
            <button type="button" onClick={() => setLines(lines.filter((_, k) => k !== i))} aria-label={`Remove ${l.name}`}
              className="w-8 h-8 rounded-full flex items-center justify-center text-chalk-soft hover:text-down-bright hover:bg-down-bright/10 transition-colors col-start-3 row-start-1 @min-[22rem]:col-start-5">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="w-3.5 h-3.5" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
            </button>
          </div>
        </li>
      ))}
    </ul>
  )
}

// "With a friend": pick the friend, my exact copies, their cards, optional cash and a note, then SEND AN OFFER (nothing moves yet)
export function FriendOfferForm({ owned, onSent }) {
  const [friends, setFriends] = useState(null)
  const [friendId, setFriendId] = useState('')
  const [theirs, setTheirs] = useState(null)       // the friend's shared collection, or null when it is private
  const [give, setGive] = useState([])
  const [want, setWant] = useState([])
  const [cashDirection, setCashDirection] = useState('none')
  const [cashAmount, setCashAmount] = useState('')
  const [notes, setNotes] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const friend = (friends || []).find(f => String(f.id) === String(friendId))

  useEffect(() => {
    apiFetch('/friends').then(r => r.json()).then(d => setFriends(d.friends || [])).catch(() => setFriends([]))
  }, [])

  useEffect(() => {
    if (!friend?.shares_collection) return
    let live = true
    apiFetch(`/friends/${friend.id}/collection`).then(r => r.ok ? r.json() : null).then(d => { if (live) setTheirs(d ? d.items || [] : null) }).catch(() => {})
    return () => { live = false }
  }, [friend?.id, friend?.shares_collection])

  const used = (lines, cid) => lines.filter(l => l.collection_id === cid).length > 0
  const pickMine = r => { if (!used(give, r.collection_id)) setGive([...give, { collection_id: r.collection_id, name: r.name, image_url: r.image_url, card_condition: r.card_condition, condition_sign: r.condition_sign, price_paid: r.price_paid, set_name: r.set_name, quantity: 1, max: r.quantity || 1, agreed_value: '', exact: true, mine: true }]) }
  const pickTheirs = r => { if (!used(want, r.collection_id)) setWant([...want, { collection_id: r.collection_id, name: r.name, image_url: r.image_url, card_condition: r.card_condition, condition_sign: r.condition_sign, set_name: r.set_name, quantity: 1, max: r.quantity || 1, agreed_value: '', exact: true }]) }
  const typeTheirs = c => setWant([...want, { poketrace_id: c.poketrace_id, name: c.name, set_name: c.set_name, image_url: c.image, quantity: 1, agreed_value: '', exact: false }])

  async function send() {
    setError('')
    if (!friendId) { setError('Pick a friend first.'); return }
    if (!give.length && !want.length) { setError('Add at least one card, on either side.'); return }
    // Amounts are read by the one money rule (1,250 is 1250, 12,5 is 12.50); something unreadable stops the offer, with the card named
    for (const l of [...give, ...want]) {
      if (String(l.agreed_value ?? '').trim() === '') continue
      const r = readMoney(l.agreed_value, { word: 'value' })
      if (r.error) { setError(`${l.name}: ${r.error}`); return }
    }
    const cash = String(cashAmount ?? '').trim() === '' ? { value: 0 } : readMoney(cashAmount, { word: 'cash amount' })
    if (cash.error && cashDirection !== 'none') { setError(cash.error); return }
    const lines = ls => ls.map(l => ({ collection_id: l.collection_id || undefined, poketrace_id: l.poketrace_id, name: l.name, set_name: l.set_name, image_url: l.image_url,
      quantity: Number(l.quantity) || 1, agreed_value: String(l.agreed_value ?? '').trim() === '' ? null : readMoney(l.agreed_value).value }))
    setSending(true)
    try {
      const res = await apiFetch('/trade-offers', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ to_user: Number(friendId), give: lines(give), want: lines(want), cash_amount: cash.value ?? 0, cash_direction: cashDirection, notes }) })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) setError(data.error || 'The offer was not sent. Nothing moved.')
      else { tell(); onSent() }
    } catch {
      setError('Could not reach the server. The offer was not sent.')
    } finally {
      setSending(false)
    }
  }

  if (friends === null) return <p className="text-sm text-chalk-soft">Loading your friends…</p>
  if (friends.length === 0) return <p className="text-sm text-chalk-soft" data-testid="no-friends">You have no friends on Buynder yet. Invite one from the Friends tab, then you can send them offers.</p>

  return (
    <div>
      <p className="text-sm text-chalk-soft mb-4">An offer moves nothing. Your friend sees it on their Trades page and has to accept it first; you can cancel it until then.</p>
      <label htmlFor="offer-friend" className={label}>Friend</label>
      <select id="offer-friend" value={friendId} onChange={e => { setFriendId(e.target.value); setError(''); setTheirs(null); setWant([]) }} className={`${fieldBase} w-full sm:w-72 mb-5`}>
        <option value="">Pick a friend…</option>
        {friends.map(f => <option key={f.id} value={f.id}>{f.username}</option>)}
      </select>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-5">
        <div className="rounded-[20px] border border-chalk/10 bg-chalk/[0.06] p-3 sm:p-4 min-w-0">
          <p className="font-semibold mb-2">Cards you give</p>
          <CopyList rows={owned} onPick={pickMine} showPaid title="your cards" />
          <Lines lines={give} setLines={setGive} title="Cards you give" />
        </div>
        <div className="rounded-[20px] border border-chalk/10 bg-chalk/[0.06] p-3 sm:p-4 min-w-0">
          <p className="font-semibold mb-2">Cards your friend gives</p>
          {!friend ? <p className="text-sm text-chalk-soft">Pick a friend first.</p>
            : friend.shares_collection ? (theirs === null ? <p className="text-sm text-chalk-soft">Loading {friend.username}&apos;s cards…</p> : <CopyList rows={theirs} onPick={pickTheirs} showPaid={false} title={`${friend.username}'s cards`} />)
              : (
                <>
                  <p className="text-xs text-chalk-soft mb-2" data-testid="private-note">{friend.username} keeps their collection private, so search for the card. They pick which copy they give when they accept, so you do not know its condition yet.</p>
                  <CardSearch onAdd={typeTheirs} />
                </>
              )}
          <Lines lines={want} setLines={setWant} title="Cards your friend gives" />
        </div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <label htmlFor="offer-cash" className={label}>Cash involved?</label>
          <div className="flex gap-2">
            <select id="offer-cash" value={cashDirection} onChange={e => setCashDirection(e.target.value)} className={`${fieldBase} w-auto shrink-0`}>
              <option value="none">No cash</option>
              <option value="paid">I pay cash</option>
              <option value="received">I get cash</option>
            </select>
            <div className="flex-1 min-w-[6rem]">
              <MoneyInput placeholder="0.00" value={cashAmount} aria-label="Cash amount" word="cash amount" disabled={cashDirection === 'none'}
                onChange={e => setCashAmount(e.target.value)} className={`${fieldBase} w-full disabled:opacity-40`} />
            </div>
          </div>
        </div>
        <div>
          <label htmlFor="offer-notes" className={label}>Note (optional)</label>
          <input id="offer-notes" type="text" maxLength={500} placeholder="League night?" value={notes} onChange={e => setNotes(e.target.value)} className={field} />
        </div>
      </div>
      <p role="alert" className="mt-3 text-sm text-down-bright empty:hidden">{error}</p>
      <button type="button" onClick={send} disabled={sending} className={`${btn.primary} mt-4 w-full sm:w-auto`}>{sending ? 'Sending…' : 'Send offer'}</button>
    </div>
  )
}
