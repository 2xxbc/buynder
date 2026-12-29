import { useEffect, useId, useState } from 'react'
import { apiFetch } from '../config'
import CardImage from './CardImage'
import useCardSearch from './useCardSearch'
import { btn, field } from './ui'
import { CONDITION_KEY, COMPANY, money, percent, cardsSent, figures, usd } from './worthGrading'

// "Is it worth grading?" under a grade check result. The person picks which card it is (we never guess), then sees the raw price and the PSA 10, 9 and 8
// prices from the card page's own data (/card-prices: the same honest rules: "Low data" and "No recent sales" stay labelled, a missing price stays missing),
// what is left after the grading costs, and which grades fall inside the estimated range. An estimate, not advice. The arithmetic is in worthGrading.js.
//   props: result (the grade result: range, condition)

const CONDITIONS = { NM: 'Near mint', LP: 'Lightly played', MP: 'Moderately played', HP: 'Heavily played', DMG: 'Damaged' }

function PriceNote({ e }) {
  if (!e) return <span className="text-chalk-soft">Not available</span>
  if (e.status === 'none' || e.price === null || e.price === undefined) {
    return <span className="text-chalk-soft">No recent sales{e.last_sale?.date ? ` (last sold ${e.last_sale.date.slice(0, 10)})` : ''}</span>
  }
  return <span>{usd(e.price)}{e.status === 'low' && <span className="ml-2 text-chalk-soft">Low data</span>}</span>
}

function Money({ id, label, value, onChange, hint, bad, inputMode = 'decimal', testid }) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm mb-1">{label}</label>
      <input id={id} className={`${field} tabular-nums`} inputMode={inputMode} autoComplete="off" value={value} onChange={e => onChange(e.target.value)}
        aria-invalid={bad || undefined} aria-describedby={`${id}-h`} data-testid={testid} />
      {/* always in the page (even when empty) and polite, so a screen reader says the hint when it changes, e.g. when the number turns out wrong */}
      <p id={`${id}-h`} aria-live="polite" className={`text-xs mt-1 ${bad ? 'text-down-bright' : 'text-chalk-soft'}`}>{hint}</p>
    </div>
  )
}

export default function WorthGrading({ result }) {
  const uid = useId()
  const [query, setQuery] = useState('')
  const [card, setCard] = useState(null)             // the card the person picked
  const [prices, setPrices] = useState(null)         // /card-prices answer
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [rawCond, setRawCond] = useState(CONDITIONS[result.condition] ? result.condition : 'NM')
  const [fee, setFee] = useState('')
  const [postage, setPostage] = useState('')
  const [cards, setCards] = useState('')
  const [insurance, setInsurance] = useState('')
  const [sellPct, setSellPct] = useState('')
  const search = useCardSearch(card ? '' : query)

  useEffect(() => {
    if (!card) return
    let off = false
    apiFetch(`/card-prices/${encodeURIComponent(card.poketrace_id)}`)
      .then(res => res.json().then(d => ({ res, d })))
      .then(({ res, d }) => {
        if (off) return
        if (!res.ok || !d || d.error) setError('Could not get prices for that card right now. Please try again in a moment.')
        else setPrices(d)
      })
      .catch(() => { if (!off) setError('Could not reach the server. Check your connection and try again.') })
      .finally(() => { if (!off) setLoading(false) })
    return () => { off = true }
  }, [card])

  function pick(c) { setCard(c); setPrices(null); setError(''); setLoading(true) }
  function change() { setCard(null); setPrices(null); setError(''); setQuery('') }

  const feeN = money(fee), postN = postage.trim() === '' ? 0 : money(postage), insN = insurance.trim() === '' ? 0 : money(insurance)
  const cardsN = cardsSent(cards), sellN = percent(sellPct)
  const entered = { postage: postN !== null, insurance: insN !== null, cards: cardsN !== null, sell: sellN !== null }
  const valid = feeN !== null && entered.postage && entered.insurance && entered.cards && entered.sell
  const raw = prices?.conditions?.[CONDITION_KEY[rawCond]]
  const f = prices ? figures({
    raw: raw?.price ?? null, graded: prices.graded, range: result.range,
    costs: { fee: valid ? feeN : null, postage: postN || 0, cards: cardsN || 1, insurance: insN || 0, sellPct: sellN || 0 },
  }) : null

  return (
    <section className="glass rounded-panel p-5 sm:p-6 mb-6" aria-labelledby={`${uid}-h`} data-testid="worth-grading">
      <h2 id={`${uid}-h`} className="font-semibold text-lg">Is it worth grading?</h2>
      <p className="text-sm text-chalk-soft mt-1 mb-4 max-w-2xl">
        An estimate, not advice. Prices are recent sales, grading can come back lower than our estimate, and postage and selling costs are extra unless you enter them below.
      </p>

      {!card && (
        <div>
          <label htmlFor={`${uid}-q`} className="block text-sm mb-1">Which card is it?</label>
          <input id={`${uid}-q`} className={field} value={query} onChange={e => setQuery(e.target.value)} placeholder="Name, set or number, for example: absol magma" autoComplete="off" data-testid="worth-search" />
          <p className="text-xs text-chalk-soft mt-1">We do not guess: choose the card from the list.</p>
          <div aria-live="polite">
            {search.searching && <p className="text-sm text-chalk-soft mt-3">Searching…</p>}
            {!search.searching && query.trim().length >= 2 && search.results.length === 0 && <p className="text-sm text-chalk-soft mt-3">{search.hint || 'No cards found. Try the name and the set.'}</p>}
          </div>
          {search.results.length > 0 && (
            <ul className="mt-3 grid gap-2 sm:grid-cols-2" data-testid="worth-results">
              {search.results.slice(0, 12).map(r => (
                <li key={r.poketrace_id}>
                  <button type="button" onClick={() => pick(r)} className="w-full flex items-center gap-3 text-left rounded-chip bg-chalk/[0.06] hover:bg-chalk/10 p-2 min-h-[44px]">
                    <CardImage src={r.image_url || r.image} alt="" className="w-10" />
                    <span className="min-w-0"><span className="block font-semibold truncate">{r.name}</span><span className="block text-sm text-chalk-soft truncate">{r.set_name}</span></span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {search.hasMore && <button type="button" className={`${btn.secondary} mt-3`} onClick={search.loadMore} disabled={search.loadingMore}>{search.loadingMore ? 'Loading…' : 'Load more'}</button>}
        </div>
      )}

      {card && (
        <div className="flex items-center gap-3 mb-5" data-testid="worth-card">
          <CardImage src={card.image_url || card.image} alt={`${card.name}, ${card.set_name}`} className="w-14" />
          <div className="min-w-0">
            <p className="font-semibold truncate">{card.name}</p>
            <p className="text-sm text-chalk-soft truncate">{card.set_name}</p>
            <button type="button" className={btn.danger} onClick={change}>Not this card</button>
          </div>
        </div>
      )}

      <div aria-live="polite">
        {loading && <p className="text-sm text-chalk-soft">Getting prices…</p>}
        {error && <p className="text-sm text-down-bright" role="alert">{error}</p>}
      </div>

      {prices && f && (
        <div>
          <div className="grid sm:grid-cols-2 gap-4 mb-5">
            <div>
              <label htmlFor={`${uid}-c`} className="block text-sm mb-1">Raw (not graded) price for this condition</label>
              <select id={`${uid}-c`} className={field} value={rawCond} onChange={e => setRawCond(e.target.value)} data-testid="worth-cond">
                {Object.entries(CONDITIONS).map(([k, v]) => <option key={k} value={k}>{v}{k === result.condition ? ' (our estimate)' : ''}</option>)}
              </select>
            </div>
            <p className="text-lg self-end pb-2" data-testid="worth-raw"><span className="text-sm text-chalk-soft">Raw now: </span><PriceNote e={raw} /></p>
          </div>

          <div className="grid sm:grid-cols-3 gap-4 mb-2">
            <Money id={`${uid}-fee`} label="Grading fee per card (US$)" value={fee} onChange={setFee} testid="worth-fee"
              bad={fee.trim() !== '' && feeN === null}
              hint="Enter the fee for the service you would use. Current fees are on psacard.com." />
            <Money id={`${uid}-post`} label="Postage, all cards together (optional)" value={postage} onChange={setPostage} bad={!entered.postage} hint={!entered.postage ? 'Numbers only, like 25 or 25.50.' : 'Shared over the cards you send.'} />
            <Money id={`${uid}-n`} label="Cards in the package" value={cards} onChange={setCards} inputMode="numeric" bad={!entered.cards} hint={!entered.cards ? 'A whole number from 1 to 500.' : 'Empty means 1.'} />
            <Money id={`${uid}-ins`} label="Insurance per card (optional)" value={insurance} onChange={setInsurance} bad={!entered.insurance} hint={!entered.insurance ? 'Numbers only.' : undefined} />
            <Money id={`${uid}-sell`} label="Selling fee % (optional)" value={sellPct} onChange={setSellPct} bad={!entered.sell} hint={!entered.sell ? 'A number from 0 to 99.' : 'Taken off both the raw and the graded sale.'} />
          </div>

          {result.range && result.range[0] < 8 && (
            <p className="mt-5 text-sm max-w-2xl" data-testid="worth-low-range">
              Your estimated range also includes grades under 8. We do not price those here, they often sell for less than the grading costs added, and the card may come back there.
            </p>
          )}

          {(() => {
            const priceCell = r => !r.found ? <span className="text-chalk-soft">Not available</span>
              : r.price === null ? <span className="text-chalk-soft">No recent sales{r.lastSold ? ` (last sold ${r.lastSold})` : ''}</span>
                : <span>{usd(r.price)}{r.status === 'low' && <span className="block text-xs text-chalk-soft">Low data</span>}</span>
            const netCell = r => r.net !== null ? usd(r.net) : <span className="text-chalk-soft">{r.price === null ? 'No price' : 'Enter the fee'}</span>
            const gainCell = r => r.gain !== null
              ? <span className={r.gain >= 0 ? 'text-up-bright' : 'text-down-bright'}>{r.gain >= 0 ? '+' : ''}{usd(r.gain)}</span>
              : <span className="text-chalk-soft">{raw?.price == null ? 'No raw price' : r.price === null ? 'No price' : 'Enter the fee'}</span>
            const mark = r => r.inRange && <span className="block text-xs font-normal text-up-bright">In your estimated range</span>
            return (
              <>
                <h3 className="font-semibold mt-5 mb-2">{COMPANY} prices from recent eBay sales</h3>
                <ul className="sm:hidden space-y-3" data-testid="worth-blocks">
                  {f.rows.map(r => (
                    <li key={r.grade} className="rounded-chip bg-chalk/[0.06] p-3" data-testid={`worth-block-${r.grade}`}>
                      <p className="font-semibold">{COMPANY} {r.grade}</p>
                      {mark(r)}
                      <dl className="mt-2 space-y-2 text-sm">
                        <div><dt className="text-chalk-soft">Price</dt><dd className="tabular-nums break-words">{priceCell(r)}</dd></div>
                        <div><dt className="text-chalk-soft">Left after costs</dt><dd className="tabular-nums break-words">{netCell(r)}</dd></div>
                        <div><dt className="text-chalk-soft">Compared with selling raw</dt><dd className="tabular-nums break-words" data-testid={`worth-gain-${r.grade}`}>{gainCell(r)}</dd></div>
                      </dl>
                    </li>
                  ))}
                </ul>
                <div className="hidden sm:block overflow-x-auto">
                  <table className="w-full text-left text-sm" data-testid="worth-table">
                    <caption className="sr-only">{COMPANY} prices from recent eBay sales</caption>
                    <thead className="text-chalk-soft">
                      <tr><th scope="col" className="py-2 pr-3 font-normal">Grade</th><th scope="col" className="py-2 pr-3 font-normal">Price</th>
                        <th scope="col" className="py-2 pr-3 font-normal">Left after costs</th><th scope="col" className="py-2 font-normal">Compared with selling raw</th></tr>
                    </thead>
                    <tbody>
                      {f.rows.map(r => (
                        <tr key={r.grade} className="border-t border-chalk/15 align-top" data-testid={`worth-row-${r.grade}`}>
                          <th scope="row" className="py-3 pr-3 font-semibold whitespace-nowrap">{COMPANY} {r.grade}{mark(r)}</th>
                          <td className="py-3 pr-3 tabular-nums">{priceCell(r)}</td>
                          <td className="py-3 pr-3 tabular-nums">{netCell(r)}</td>
                          <td className="py-3 tabular-nums" data-testid={`worth-gain-${r.grade}`}>{gainCell(r)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )
          })()}

          <p className="mt-4 text-sm" data-testid="worth-breakeven">
            {f.breakEven !== null
              ? <><strong>Break-even sale price: {usd(f.breakEven)}.</strong> <span className="text-chalk-soft">A graded copy must sell for at least this to match selling it raw (raw price + grading costs{sellN ? ', plus the selling fee' : ''}).</span></>
              : <span className="text-chalk-soft">{!valid ? 'Enter the grading fee to see the break-even sale price.' : 'There is no recent raw price for this condition, so no break-even can be worked out.'}</span>}
          </p>
          <p className="mt-2 text-xs text-chalk-soft max-w-2xl">
            Graded prices count eBay sales; the sale counts PokeTrace gives for a grade are lifetime totals, so a grade with fewer than 10 sales is marked Low data and a grade with no sale in the last 30 days shows no price. A missing price is never estimated.
          </p>
        </div>
      )}
    </section>
  )
}
