import { useState, useEffect, useId } from 'react'
import { apiFetch } from '../config'
import CardImage from '../components/CardImage'
import Change from '../components/Change'
import { btn, field, fieldBase, label, money, signedMoney, upDown } from '../components/ui'
import { localToday } from '../components/niceDate'
import { usePolling } from '../components/usePolling'
import { tradeDay, tradeDayKey } from '../components/moment'
import CardSearch from '../components/CardSearch'
import MoneyInput from '../components/MoneyInput'
import { readMoney } from '../components/salePrice'
import { copyText } from '../components/tradeText'
import { OffersPanel, FriendOfferForm, OFFERS_CHANGED } from '../components/FriendOffers'

// One side of the trade: a list of cards, each with an editable agreed value (blank = unknown, 0 = typed 0).
// `owned` (the "gave" side only) is the person's collection: each card given picks WHICH copy leaves it.
function BundleSide({ title, cards, setCards, owned }) {
  const uid = useId()
  function addCard(card) {
    const copies = owned ? owned.filter(o => o.poketrace_id === card.poketrace_id) : null
    setCards([...cards, { ...card, agreed_value: '', copies, collection_id: copies && copies.length === 1 ? copies[0].collection_id : '' }])
  }
  function removeCard(idx) {
    setCards(cards.filter((_, i) => i !== idx))
  }
  function setValue(idx, val) {
    setCards(cards.map((c, i) => i === idx ? { ...c, agreed_value: val } : c))
  }
  function setCopy(idx, val) {
    setCards(cards.map((c, i) => i === idx ? { ...c, collection_id: val } : c))
  }

  const total = cards.reduce((sum, c) => sum + (readMoney(c.agreed_value).value ?? 0), 0)

  return (
    <fieldset className="rounded-[20px] border border-chalk/10 bg-chalk/[0.06] p-3 sm:p-4 min-w-0 h-full">
      {/* the group label for screen readers; the title people see sits inside the box, above the search field */}
      <legend className="sr-only">{title}</legend>
      <p aria-hidden="true" className="font-semibold mb-2">{title}</p>
      <CardSearch onAdd={addCard} />
      <ul className="mt-3 space-y-2">
        {cards.length === 0 && <li className="text-sm text-chalk-soft">No cards added yet.</li>}
        {cards.map((c, idx) => (
          <li key={idx} className="@container bg-chalk/[0.06] rounded-[14px] p-2">
            {/* picture | name | value | x in one row; when the box is too narrow only the value drops below the name */}
            <div className="grid items-center gap-x-2 gap-y-2 grid-cols-[2rem_minmax(0,1fr)_2rem] @min-[16.5rem]:grid-cols-[2rem_minmax(0,1fr)_5.5rem_2rem]">
              <CardImage src={c.image} alt="" className="w-8" />
              <div className="min-w-0">
                <p className="text-sm font-semibold break-words">{c.name}</p>
                <p className="text-xs text-chalk-soft truncate">Market {c.display_price ? `$${c.display_price}` : '—'}</p>
              </div>
              <MoneyInput note={false} placeholder="Value $" value={c.agreed_value} word="value"
                aria-label={`Agreed value for ${c.name}`}
                onChange={e => setValue(idx, e.target.value)}
                className={`${fieldBase} min-w-0 w-full text-sm px-2 py-1.5 col-start-2 col-span-2 row-start-2 @min-[16.5rem]:col-start-3 @min-[16.5rem]:col-span-1 @min-[16.5rem]:row-start-1`} />
              <button type="button" onClick={() => removeCard(idx)} aria-label={`Remove ${c.name}`}
                className="w-8 h-8 shrink-0 rounded-full flex items-center justify-center text-chalk-soft hover:text-down-bright hover:bg-down-bright/10 transition-colors col-start-3 row-start-1 @min-[16.5rem]:col-start-4">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="w-3.5 h-3.5" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
              </button>
            </div>
            {c.copies && (
              c.copies.length === 0 ? (
                <p className="text-xs text-chalk-soft mt-2" data-testid="not-owned">You do not own this card, so nothing will be taken out of your collection for it.</p>
              ) : c.copies.length === 1 ? (
                <p className="text-xs text-chalk-soft mt-2">This copy leaves your collection: {copyText(c.copies[0])}.</p>
              ) : (
                <div className="mt-2">
                  <label className="block text-xs font-semibold text-chalk-soft mb-1" htmlFor={`copy-${uid}-${idx}`}>Which copy did you give?</label>
                  <select id={`copy-${uid}-${idx}`} value={c.collection_id} onChange={e => setCopy(idx, e.target.value)} className={`${fieldBase} w-full text-sm px-2.5 py-1.5`} data-testid="copy-picker">
                    <option value="">Pick a copy…</option>
                    {c.copies.map(o => <option key={o.collection_id} value={o.collection_id}>{copyText(o)}</option>)}
                  </select>
                </div>
              )
            )}
          </li>
        ))}
      </ul>
      {cards.length > 0 && (
        <p className="text-sm text-chalk-soft mt-3 text-right">Agreed total <span className="text-chalk font-bold tabular-nums">{money(total)}</span></p>
      )}
    </fieldset>
  )
}

function TradeSide({ title, total, cards }) {
  return (
    <div>
      <h3 className="text-sm font-semibold mb-2">
        {title} <span className="font-normal text-chalk-soft">market {cards.length === 0 ? money(0) : total != null ? money(total) : '—'}</span>
      </h3>
      <ul>
        {cards.length === 0 && <li className="text-sm text-chalk-soft py-1.5 border-t border-chalk/10">Nothing</li>}
        {cards.map((c, i) => (
          <li key={i} className="flex flex-wrap justify-between gap-x-3 text-sm py-1.5 border-t border-chalk/10">
            <span className="min-w-0 break-words">{c.name}</span>
            <span className="text-chalk-soft tabular-nums">agreed {money(c.agreed)}, now {money(c.market_now)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

// Newest first by the day THIS visitor sees (an accepted offer shows the visitor's own day), then by id; hand-typed dates stay as typed
const sortTrades = list => [...list].sort((a, b) => tradeDayKey(b).localeCompare(tradeDayKey(a)) || b.id - a.id)

function Trades() {
  const [trades, setTrades] = useState([])
  const [loading, setLoading] = useState(true)
  const [showForm, setShowForm] = useState(false)
  const [saving, setSaving] = useState(false)

  const [gaveCards, setGaveCards] = useState([])
  const [gotCards, setGotCards] = useState([])
  const [cashDirection, setCashDirection] = useState('none')
  const [cashAmount, setCashAmount] = useState('')
  const [tradeDate, setTradeDate] = useState(() => localToday())
  const [owned, setOwned] = useState([])
  const [notes, setNotes] = useState('')
  const [mode, setMode] = useState('me')                 // 'me' = just record it; 'friend' = send an offer
  const [offers, setOffers] = useState([])
  const [offersAvailable, setOffersAvailable] = useState(false)

  function loadTrades() {
    apiFetch('/trades')
      .then(res => res.json())
      .then(data => { setTrades(sortTrades(data.trades || [])); setLoading(false) })
      .catch(() => setLoading(false))
  }

  function loadOffers() {
    apiFetch('/trade-offers').then(r => r.ok ? r.json() : null)
      .then(d => { setOffersAvailable(Boolean(d?.available)); setOffers(d?.offers || []) })
      .catch(() => {})                       // a failed check keeps what is on screen; the next one tries again
  }
  // answering an offer can add a trade to my list, so reload both
  function reloadAll() { loadOffers(); loadTrades() }

  useEffect(() => { loadTrades(); loadOffers() }, [])

  // The friend answers on their own phone: while an offer of mine is waiting, check again when the page comes back into view and about every 30 seconds (only while it is visible).
  // Only the lists are replaced; the form, a picked copy and what is typed are separate state and stay as they are.
  const anyOpen = offers.some(o => o.status === 'open')
  usePolling(() => { reloadAll(); window.dispatchEvent(new Event(OFFERS_CHANGED)) }, anyOpen)

  // my collection, so each card I give can say which copy leaves it (reloaded each time the form opens)
  useEffect(() => {
    if (!showForm) return
    apiFetch('/collection').then(r => r.json()).then(d => setOwned(Array.isArray(d) ? d : (d.items || []))).catch(() => setOwned([]))
  }, [showForm])

  async function ensureCard(card) {
    const res = await apiFetch(`/save-card-poketrace/${encodeURIComponent(card.poketrace_id)}?watchlist=0`, { method: 'POST' })
    const data = await res.json()
    return data.product_id || null
  }

  function resetForm() {
    setGaveCards([]); setGotCards([])
    setCashDirection('none'); setCashAmount('')
    setTradeDate(localToday()); setNotes('')
  }

  async function submitTrade() {
    if (gaveCards.length === 0 && gotCards.length === 0) {
      alert('Add at least one card, on either side. (A gift, or a card sold for cash, needs cards on one side only.)')
      return
    }
    // Every amount is read by the one money rule BEFORE anything is saved: 1,250 is 1250, 12,5 is 12.50, something unreadable is refused with its card named.
    for (const c of [...gaveCards, ...gotCards]) {
      if (String(c.agreed_value ?? '').trim() === '') continue
      const r = readMoney(c.agreed_value, { word: 'value' })
      if (r.error) { alert(`${c.name}: ${r.error}`); return }
    }
    const cash = String(cashAmount ?? '').trim() === '' ? { value: 0 } : readMoney(cashAmount, { word: 'cash amount' })
    if (cash.error && cashDirection !== 'none') { alert(cash.error); return }
    setSaving(true)
    try {
      // Save every card into our system to get product_ids
      const value = c => (String(c.agreed_value ?? '').trim() === '' ? null : readMoney(c.agreed_value).value)   // blank = unknown, a typed 0 stays 0 (checked above, before anything is saved)
      const gavePayload = []
      for (const c of gaveCards) {
        if (c.copies && c.copies.length > 1 && !c.collection_id) {
          alert(`Pick which copy of ${c.name} you gave.`)
          setSaving(false)
          return
        }
        const pid = await ensureCard(c)
        gavePayload.push({ product_id: pid, name: c.name, agreed_value: value(c), collection_id: c.collection_id ? Number(c.collection_id) : null })
      }
      const gotPayload = []
      for (const c of gotCards) {
        const pid = await ensureCard(c)
        gotPayload.push({ product_id: pid, name: c.name, agreed_value: value(c) })
      }

      const res = await apiFetch('/log-trade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          trade_date: tradeDate,
          cash_amount: cash.value ?? 0,
          cash_direction: cashDirection,
          notes,
          gave: gavePayload,
          got: gotPayload,
        }),
      })
      const data = await res.json()
      if (data.success) {
        if (data.not_removed?.length) alert(`Saved. These cards were not in your collection, so nothing was taken out for them: ${data.not_removed.join(', ')}.`)
        setShowForm(false)
        resetForm()
        loadTrades()
      } else {
        alert(data.error || 'The trade was not saved. Please check the form and try again.')
      }
    } catch {
      alert('The trade was not saved. Check your connection and try again; your cards are unchanged.')
    } finally {
      setSaving(false)
    }
  }

  function deleteTrade(id) {
    if (!confirm('Delete this trade record? Your collection will NOT change: cards you gave stay out of it and cards you received stay in it. Fix those in My cards if needed.')) return
    apiFetch(`/delete-trade/${id}`, { method: 'DELETE' })
      .then(res => {
        if (!res.ok && res.status !== 404) throw new Error()      // 404: already deleted somewhere else, so just refresh
        loadTrades()
      })
      .catch(() => alert('Could not delete that trade. Check your connection and try again.'))
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-4 mb-6">
        <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Trades</h1>
        <button type="button" onClick={() => { setShowForm(!showForm); if (showForm) resetForm() }}
          aria-expanded={showForm}
          className={showForm ? `${btn.secondary} py-2.5` : `${btn.primary} py-2.5`}>
          {showForm ? 'Cancel' : 'Log a trade'}
        </button>
      </div>

      {showForm && (
        <section aria-labelledby="log-trade-heading" className="glass rounded-panel p-5 sm:p-6 mb-10">
          <h2 id="log-trade-heading" className="font-display text-xl font-semibold mb-4">Log a trade</h2>
          {offersAvailable && (
            <div role="group" aria-label="Who is the trade with?" className="inline-flex gap-1 p-1 rounded-full bg-chalk/[0.06] mb-5">
              {[['me', 'Just me'], ['friend', 'With a friend']].map(([v, text]) => (
                <button key={v} type="button" aria-pressed={mode === v} onClick={() => setMode(v)}
                  className={`px-4 py-2 rounded-full text-sm font-semibold transition-colors ${mode === v ? 'bg-chalk text-stage' : 'text-chalk-soft hover:text-chalk'}`}>{text}</button>
              ))}
            </div>
          )}
          {offersAvailable && mode === 'friend' ? (
            <FriendOfferForm owned={owned} onSent={() => { setShowForm(false); setMode('me'); loadOffers() }} />
          ) : (<>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-5">
            <BundleSide title="Cards you gave away" cards={gaveCards} setCards={setGaveCards} owned={owned} />
            <BundleSide title="Cards you received" cards={gotCards} setCards={setGotCards} />
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label htmlFor="trade-cash" className={label}>Cash involved?</label>
              <div className="flex gap-2">
                <select id="trade-cash" value={cashDirection} onChange={e => setCashDirection(e.target.value)}
                  className={`${fieldBase} w-auto shrink-0`}>
                  <option value="none">No cash</option>
                  <option value="paid">I paid cash</option>
                  <option value="received">I got cash</option>
                </select>
                <div className="flex-1 min-w-[6rem]">
                  <MoneyInput placeholder="0.00" value={cashAmount} aria-label="Cash amount" word="cash amount"
                    disabled={cashDirection === 'none'}
                    onChange={e => setCashAmount(e.target.value)}
                    className={`${fieldBase} w-full disabled:opacity-40`} />
                </div>
              </div>
            </div>
            <div>
              <label htmlFor="trade-date" className={label}>Trade date</label>
              <input id="trade-date" type="date" value={tradeDate} onChange={e => setTradeDate(e.target.value)} className={field} />
            </div>
            <div>
              <label htmlFor="trade-notes" className={label}>Notes</label>
              <input id="trade-notes" type="text" placeholder="League night" value={notes}
                onChange={e => setNotes(e.target.value)} className={field} />
            </div>
          </div>
          <button type="button" onClick={submitTrade} disabled={saving} className={`${btn.primary} mt-6 w-full sm:w-auto`}>
            {saving ? 'Saving…' : 'Save trade'}
          </button>
          </>)}
        </section>
      )}

      {offersAvailable && <OffersPanel offers={offers} reload={reloadAll} />}

      {loading ? (
        <div className="h-48 rounded-panel shimmer" aria-hidden="true" />
      ) : trades.length === 0 ? (
        <div className="glass rounded-panel text-center py-16 px-6">
          <p className="font-semibold">No trades logged yet.</p>
          <p className="text-sm text-chalk-soft mt-1">Use “Log a trade” to record one.</p>
        </div>
      ) : (
        <ul className="space-y-4">
          {trades.map(t => (
            <li key={t.id} className="glass rounded-panel p-5 sm:p-6">
              <div className="flex items-start justify-between gap-4 mb-4">
                <p className="text-sm text-chalk-soft">{tradeDay(t)}</p>
                <div className="flex items-start gap-4">
                  <div className="text-right">
                    {t.pct_now == null
                      ? <span className="font-bold text-chalk-soft">—</span>
                      : <Change value={t.pct_now} className="text-lg" />}
                    <span className={`block text-xs tabular-nums ${t.net_now == null ? 'text-chalk-soft' : upDown(t.net_now)}`}>
                      {signedMoney(t.net_now)} now
                    </span>
                  </div>
                  <button type="button" onClick={() => deleteTrade(t.id)} className={btn.danger}>Delete</button>
                </div>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                <TradeSide title="Gave" total={t.gave_market_total} cards={t.gave_cards} />
                <TradeSide title="Got" total={t.got_market_total} cards={t.got_cards} />
              </div>
              {t.cash_direction !== 'none' && (
                <p className="text-sm text-chalk-soft mt-4">
                  Cash: {t.cash_direction === 'paid' ? 'you paid' : 'you received'} {money(t.cash_amount)}
                </p>
              )}
              {t.notes && <p className="text-sm text-chalk-soft mt-1 italic break-words">{t.notes}</p>}
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

export default Trades
