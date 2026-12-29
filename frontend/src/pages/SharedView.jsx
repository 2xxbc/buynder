import { useState, useEffect, useCallback, useRef } from 'react'
import { momentTime, tradeDay } from '../components/moment'
import { Link, useParams } from 'react-router-dom'
import { apiFetch } from '../config'
import CardImage from '../components/CardImage'
import CardLink from '../components/CardLink'
import { btn, money } from '../components/ui'
import PriceNow, { SignNote } from '../components/PriceNow'

const REFRESH_MS = 60000

const clock = iso => momentTime(iso) || ''

function SharedView() {
  const { token } = useParams()
  const [data, setData] = useState(null)
  const [gone, setGone] = useState(false)          // revoked, expired, full or unknown: all say the same thing
  const [needsLogin, setNeedsLogin] = useState(false)
  const [failed, setFailed] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const counted = useRef(false)                    // only the first load counts as a view; refreshes don't

  const load = useCallback(async () => {
    try {
      const res = await apiFetch(`/shared/${token}${counted.current ? '?poll=1' : ''}`)
      const d = await res.json()
      if (res.ok) { counted.current = true; setData(d); setFailed(false); setGone(false) }
      else if (d.inactive) setGone(true)
      else if (res.status === 401) setNeedsLogin(true)
      else setFailed(true)
    } catch { setFailed(true) }
  }, [token])

  // The state is set after the request returns, not during the effect, so the rule's warning doesn't apply
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { load() }, [load])

  // Keep the page live: ask again every minute while it's open and visible
  useEffect(() => {
    if (!data) return
    const tick = () => { if (!document.hidden) { setRefreshing(true); load().finally(() => setRefreshing(false)) } }
    const id = setInterval(tick, REFRESH_MS)
    return () => clearInterval(id)
  }, [data, load])

  if (gone) {
    return (
      <div className="max-w-md mx-auto text-center glass rounded-panel p-8 sm:p-10 my-10">
        <h1 className="font-display text-2xl font-semibold">This link is no longer active</h1>
        <p className="text-chalk-soft mt-3">It may have expired, been turned off, or reached its viewer limit. Ask the person who sent it for a new one.</p>
        <Link to="/" className={`${btn.primary} mt-6`}>Go to Buynder</Link>
      </div>
    )
  }
  if (needsLogin) {
    return (
      <div className="max-w-md mx-auto text-center glass rounded-panel p-8 sm:p-10 my-10">
        <h1 className="font-display text-2xl font-semibold">Log in to view this</h1>
        <p className="text-chalk-soft mt-3">Someone shared their collection with you. Log in or create an account to see it.</p>
        <div className="flex flex-wrap gap-3 justify-center mt-6">
          <Link to="/login" className={btn.secondary}>Log in</Link>
          <Link to="/signup" className={btn.primary}>Create account</Link>
        </div>
      </div>
    )
  }
  if (failed && !data) {
    return (
      <div className="max-w-md mx-auto text-center glass rounded-panel p-8 sm:p-10 my-10">
        <h1 className="font-display text-2xl font-semibold">We couldn't load this</h1>
        <p className="text-chalk-soft mt-3">Check your connection and try again.</p>
        <button type="button" onClick={load} className={`${btn.primary} mt-6`}>Try again</button>
      </div>
    )
  }
  if (!data) return <div className="h-64 rounded-panel shimmer" aria-hidden="true" />

  const total = data.collection.reduce((sum, c) => sum + (c.current_price == null ? 0 : c.current_price * (c.quantity || 1)), 0)
  const title = data.include_collection && data.include_watchlist ? 'collection and watchlist'
    : data.include_watchlist ? 'watchlist' : 'collection'

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-4 mb-8">
        <div className="min-w-0">
          <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight break-words">{data.owner_name}'s {title}</h1>
          <p className="text-chalk-soft mt-1">View-only, updates by itself</p>
        </div>
        <p className="glass rounded-full px-4 py-2 text-sm">
          {/* the clock stays out of the live region (it would be read out at every refresh); only "couldn't refresh" is said, politely */}
          <span aria-live="off">
            <span className="text-chalk-soft">Last updated </span>
            <span className="font-semibold tabular-nums">{clock(data.generated_at)}</span>
            {refreshing && <span className="text-chalk-soft"> · refreshing…</span>}
          </span>
          <span role="status" aria-live="polite" className="text-down-bright">{failed ? " · couldn't refresh" : ''}</span>
        </p>
      </div>

      {data.include_collection && (
        <>
          <h2 className="font-display text-xl font-semibold mb-1">Collection <span className="text-chalk-soft">({data.collection.length})</span></h2>
          {data.collection.length > 0 && <p className="text-sm text-chalk-soft mb-4">Worth about <span className="tabular-nums text-chalk">{money(total)}</span></p>}
          {data.collection.length === 0 ? (
            <p className="text-chalk-soft mb-10">No cards in the collection yet.</p>
          ) : (
            <ul className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3 sm:gap-4 mb-12">
              {data.collection.map((c, i) => (
                <li key={i} className={`glass rounded-[20px] p-3 sm:p-4 ${c.price_note ? 'col-span-2 sm:col-span-1' : ''}`}>
                  <CardLink id={c.poketrace_id} picture className={`mb-3 ${c.price_note ? 'block max-w-[11rem] mx-auto sm:max-w-none' : ''}`}><CardImage src={c.image_url} alt={c.poketrace_id ? '' : c.name} className="w-full" /></CardLink>
                  <p className="font-semibold text-sm sm:text-base truncate"><CardLink id={c.poketrace_id}>{c.name}</CardLink></p>
                  <p className="text-xs sm:text-sm text-chalk-soft truncate">{c.set_name}</p>
                  <p className="font-display text-lg font-semibold tabular-nums mt-2"><PriceNow item={c} noSignNote /></p>
                  <p className="text-xs text-chalk-soft mt-0.5">Qty {c.quantity}{data.show_paid && c.price_paid != null && <>, paid {money(c.price_paid)}</>}</p>
                  <SignNote item={c} className="mt-1" />
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {data.include_watchlist && (
        <>
          <h2 className="font-display text-xl font-semibold mb-4">Watchlist <span className="text-chalk-soft">({data.watchlist.length})</span></h2>
          {data.watchlist.length === 0 ? (
            <p className="text-chalk-soft mb-10">Nothing on the watchlist yet.</p>
          ) : (
            <ul className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3 sm:gap-4 mb-12">
              {data.watchlist.map((c, i) => (
                <li key={i} className="glass rounded-[20px] p-3 sm:p-4">
                  <CardLink id={c.poketrace_id} picture className="mb-3"><CardImage src={c.image_url} alt={c.poketrace_id ? '' : c.name} className="w-full" /></CardLink>
                  <p className="font-semibold text-sm sm:text-base truncate"><CardLink id={c.poketrace_id}>{c.name}</CardLink></p>
                  <p className="text-xs sm:text-sm text-chalk-soft truncate">{c.set_name}</p>
                  <p className="font-display text-lg font-semibold tabular-nums mt-2">{c.latest_price == null ? <span className="text-chalk-soft text-sm font-sans">No recent sales</span> : money(c.latest_price)}</p>
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {data.trades.length > 0 && (
        <>
          <h2 className="font-display text-xl font-semibold mb-4">Trades <span className="text-chalk-soft">({data.trades.length})</span></h2>
          <ul className="space-y-3">
            {data.trades.map(t => (
              <li key={t.id} className="glass rounded-panel p-4 sm:p-5">
                <p className="text-sm text-chalk-soft mb-3">{tradeDay(t)}</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {[['Gave', t.gave_cards], ['Got', t.got_cards]].map(([h, cards]) => (
                    <div key={h}>
                      <h3 className="text-sm font-semibold mb-1">{h}</h3>
                      {cards.map((c, i) => <p key={i} className="text-sm">{c.name} <span className="text-chalk-soft tabular-nums">({money(c.agreed)})</span></p>)}
                    </div>
                  ))}
                </div>
                {t.cash_direction !== 'none' && <p className="text-sm text-chalk-soft mt-3">Cash {t.cash_direction === 'paid' ? 'paid' : 'received'}: {money(t.cash_amount)}</p>}
                {t.notes && <p className="text-sm text-chalk-soft mt-1 italic break-words">{t.notes}</p>}
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  )
}

export default SharedView
