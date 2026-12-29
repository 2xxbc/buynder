import { memo, useState, useEffect, useCallback, useMemo } from 'react'
import MoneyInput from '../components/MoneyInput'
import useMediaQuery from '../components/useMediaQuery'
import { Link } from 'react-router-dom'
import { apiFetch } from '../config'
import ShareManager from '../components/ShareManager'
import QuickAdd from '../components/QuickAdd'
import CardImage from '../components/CardImage'
import Modal from '../components/Modal'
import Stat from '../components/Stat'
import SealedHoldings from '../components/SealedHoldings'
import PriceNow, { SignNote } from '../components/PriceNow'
import { btn, field, label, money, signedMoney, upDown, conditionLabel, conditionOptions, splitPick } from '../components/ui'
import { useAuth } from '../AuthContext'
import { parseSalePrice, moneyPreview } from '../components/salePrice'
import { SORTS, filterAndSort, viewTotals, downloadCsv } from '../components/collectionTools'

// The full card page for a collection row: the PokeTrace page when we know its id, else the saved-card page (same page).
// "from" lets the card page offer "Back to my collection".
const cardPath = item => item.poketrace_id ? `/card/${item.poketrace_id}` : item.product_id ? `/card/saved/${item.product_id}` : null
const LINK_FOCUS = 'rounded-chip focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-chalk'
function CardLink({ item, children, className = '', ...rest }) {
  const to = cardPath(item)
  if (!to) return <span className={className}>{children}</span>
  return <Link to={to} state={{ from: 'collection' }} className={`${LINK_FOCUS} ${className}`} {...rest}>{children}</Link>
}

// What a row shows. These are separate, memoized components so that typing in a box (sell, price paid, bulk) does not redraw
// every row: a row only redraws when its own props change (the handlers below are kept stable with useCallback).
const PaidCell = memo(function PaidCell({ item, onPricing }) {
  return item.price_paid == null ? (
    <span className="inline-flex flex-wrap items-baseline gap-x-2">
      <span aria-hidden="true">—</span>
      <button type="button" onClick={() => onPricing(item)}
        className="text-sm font-semibold underline underline-offset-2 decoration-chalk/30 hover:decoration-chalk"
        aria-label={`Add the price you paid for ${item.name}`}>
        Add price
      </button>
    </span>
  ) : (
    <button type="button" onClick={() => onPricing(item)} title="Edit price paid"
      className="inline-block py-1.5 tabular-nums underline-offset-2 decoration-chalk/30 hover:underline"
      aria-label={`${money(item.price_paid)} paid for ${item.name}. Edit`}>
      {money(item.price_paid)}
    </button>
  )
})

function Pnl({ item }) {
  return item.profit_loss == null
    ? <span className="text-chalk-soft" aria-label="Unknown">—</span>
    : <span className={upDown(item.profit_loss)}>{signedMoney(item.profit_loss)}</span>
}

function RowActions({ item, onSell, onRemove }) {
  return (
    <div className="flex items-center gap-3">
      <button type="button" onClick={() => onSell(item)}
        className="rounded-full bg-chalk text-stage text-sm font-semibold px-4 py-1.5 hover:bg-chalk/85 transition-colors">
        Sell
      </button>
      <button type="button" onClick={() => onRemove(item.collection_id)} className={btn.danger}
        aria-label={`Remove ${item.name} from collection`}>
        Remove
      </button>
    </div>
  )
}

// Phones and tablets: stacked rows
const CardList = memo(function CardList({ shown, selected, onToggle, onSell, onPricing, onRemove }) {
  return (
      <ul className="divide-y divide-chalk/10">
        {shown.map((item, i) => (
          <li key={item.collection_id ?? i} className="p-4 flex flex-wrap gap-x-3 gap-y-2 [content-visibility:auto] [contain-intrinsic-size:auto_11rem]">
            <input type="checkbox" checked={selected.has(item.collection_id)} onChange={() => onToggle(item.collection_id)}
              aria-label={`Select ${item.name}`} className="w-5 h-5 mt-1 shrink-0 accent-chalk" />
            <CardLink item={item} tabIndex={-1} aria-hidden="true" className="shrink-0 self-start"><CardImage src={item.image_url} alt="" className="w-14" /></CardLink>
            <div className="flex-1 min-w-0">
              <p className="font-semibold truncate"><CardLink item={item} className="hover:underline underline-offset-2">{item.name}</CardLink></p>
              <p className="text-sm text-chalk-soft truncate">{item.set_name}</p>
              <p className="text-xs text-chalk-soft mt-1">
                {conditionLabel(item.card_condition || 'NEAR_MINT', item.condition_sign)}, qty {item.quantity}
                {item.priority === 'high' && ', high priority'}
              </p>
              <dl className="grid grid-cols-3 gap-2 mt-2 text-sm tabular-nums">
                <div><dt className="text-xs text-chalk-soft">Paid</dt><dd><PaidCell item={item} onPricing={onPricing} /></dd></div>
                <div><dt className="text-xs text-chalk-soft">Now</dt><dd><PriceNow item={item} noSignNote /></dd></div>
                <div><dt className="text-xs text-chalk-soft">P&L</dt><dd className="font-bold whitespace-nowrap"><Pnl item={item} /></dd></div>
              </dl>
              <div className="mt-3"><RowActions item={item} onSell={onSell} onRemove={onRemove} /></div>
            </div>
            {/* the plus/minus note is long: its own full-width line under the whole row, not squeezed into the Now column */}
            <SignNote item={item} className="basis-full" />
          </li>
        ))}
      </ul>
  )
})

// Laptop and desktop: table
const CardTable = memo(function CardTable({ shown, selected, onToggle, allSelected, onToggleAll, onSell, onPricing, onRemove }) {
  return (
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-chalk-soft">
              <th scope="col" className="px-5 py-3 w-10">
                <input type="checkbox" checked={allSelected} onChange={onToggleAll} aria-label="Select all shown cards" className="w-4 h-4 accent-chalk" />
              </th>
              <th scope="col" className="font-semibold px-3 py-3">Card</th>
              <th scope="col" className="font-semibold px-3 py-3">Qty</th>
              <th scope="col" className="font-semibold px-3 py-3 text-right">Paid</th>
              <th scope="col" className="font-semibold px-3 py-3 text-right">Current</th>
              <th scope="col" className="font-semibold px-3 py-3">Condition</th>
              <th scope="col" className="font-semibold px-3 py-3 text-right">P&L</th>
              <th scope="col" className="font-semibold px-3 py-3">Priority</th>
              <th scope="col" className="px-5 py-3"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {shown.map((item, i) => (
              <tr key={item.collection_id ?? i} className="border-t border-chalk/10">
                <td className="px-5 py-3">
                  <input type="checkbox" checked={selected.has(item.collection_id)} onChange={() => onToggle(item.collection_id)}
                    aria-label={`Select ${item.name}`} className="w-4 h-4 accent-chalk" />
                </td>
                <td className="px-3 py-3">
                  <div className="flex items-center gap-3">
                    <CardLink item={item} tabIndex={-1} aria-hidden="true" className="shrink-0"><CardImage src={item.image_url} alt="" className="w-11" /></CardLink>
                    <div className="min-w-0">
                      <p className="font-semibold"><CardLink item={item} className="hover:underline underline-offset-2">{item.name}</CardLink></p>
                      <p className="text-chalk-soft">{item.set_name}</p>
                    </div>
                  </div>
                </td>
                <td className="px-3 py-3 tabular-nums">{item.quantity}</td>
                <td className="px-3 py-3 text-right tabular-nums"><PaidCell item={item} onPricing={onPricing} /></td>
                <td className="px-3 py-3 text-right tabular-nums"><PriceNow item={item} /></td>
                <td className="px-3 py-3">
                  <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-chalk/[0.07] whitespace-nowrap">
                    {conditionLabel(item.card_condition || 'NEAR_MINT', item.condition_sign)}
                  </span>
                </td>
                <td className="px-3 py-3 text-right font-bold tabular-nums"><Pnl item={item} /></td>
                <td className="px-3 py-3 capitalize">{item.priority}</td>
                <td className="px-5 py-3"><RowActions item={item} onSell={onSell} onRemove={onRemove} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

  )
})

function Collection() {
  const { user } = useAuth()
  const [items, setItems] = useState([])
  const [stats, setStats] = useState({ total_paid: 0, total_value: 0, unrealized_pnl: 0 })
  const [loading, setLoading] = useState(true)
  const [sellingItem, setSellingItem] = useState(null)
  const [sellForm, setSellForm] = useState({ sale_price: '', platform: '', notes: '', quantity: '1' })
  const [sellSaving, setSellSaving] = useState(false)
  const [sellError, setSellError] = useState('')
  const [pricingItem, setPricingItem] = useState(null) // the item whose "price paid" is being edited
  const [paidInput, setPaidInput] = useState('')
  const [paidError, setPaidError] = useState('')
  const [savingPaid, setSavingPaid] = useState(false)
  const [onlyUnpriced, setOnlyUnpriced] = useState(false)
  const [quickAdd, setQuickAdd] = useState(false)
  // Find and organise: search, set and condition filters, sort, and a selection for bulk edits
  const [query, setQuery] = useState('')
  const [setFilter, setSetFilter] = useState('')
  const [condFilter, setCondFilter] = useState('')
  const [sort, setSort] = useState('newest')
  const [selected, setSelected] = useState(() => new Set())
  const [bulkOpen, setBulkOpen] = useState(false)
  const [bulk, setBulk] = useState({ condition: '', paid: '', clearPaid: false })
  const [bulkError, setBulkError] = useState('')
  const [bulkSaving, setBulkSaving] = useState(false)
  const [notice, setNotice] = useState('')
  const wide = useMediaQuery('(min-width: 1024px)')

  const loadCollection = useCallback(() => {
    apiFetch('/collection')
      .then(res => res.json())
      .then(data => {
        setItems(data.items || [])
        setStats(data.stats || {})
        setSelected(new Set())
        setLoading(false)
      })
      .catch(() => setLoading(false))
  }, [])

  useEffect(() => {
    loadCollection()
  }, [loadCollection])

  // Remove a copy. Already gone (another tab): the list just refreshes. A real failure says so, in words, instead of nothing.
  const removeItem = useCallback(async collectionId => {
    if (!confirm('Remove this from your collection?')) return
    setNotice('')
    try {
      const res = await apiFetch(`/remove-from-collection/${collectionId}`, { method: 'DELETE' })
      if (!res.ok && res.status !== 404) throw new Error()
      loadCollection()
    } catch {
      setNotice('Could not remove that card. Check your connection and try again.')
    }
  }, [loadCollection])

  // Open the sell box for a row
  const startSell = useCallback(item => { setSellError(''); setSellForm(f => ({ ...f, quantity: '1' })); setSellingItem(item) }, [])

  // Confirm sale: check the price here first, then ask the server. The box stays open with what was typed on ANY failure, shows the reason, and the button is locked while saving.
  async function markSold() {
    if (!sellingItem || sellSaving) return
    const have = Number(sellingItem.quantity) || 1
    const qtyText = String(sellForm.quantity ?? '1').trim()
    const sellQty = /^\d+$/.test(qtyText) ? parseInt(qtyText, 10) : NaN
    if (have > 1 && !(sellQty >= 1 && sellQty <= have)) { setSellError(`You have ${have} of these. Enter a number from 1 to ${have}.`); return }
    const parsed = parseSalePrice(sellForm.sale_price)
    if (parsed.error) { setSellError(parsed.error); return }
    setSellSaving(true); setSellError('')
    try {
      const res = await apiFetch(`/mark-sold/${sellingItem.collection_id}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sale_price: parsed.value, quantity: have > 1 ? sellQty : 1, platform: sellForm.platform, notes: sellForm.notes }),
      })
      const data = await res.json().catch(() => null)
      if (res.status === 404) {                     // already gone (sold or removed in another tab): refresh, and say plainly that no sale was recorded
        setSellingItem(null); setSellForm({ sale_price: '', platform: '', notes: '', quantity: '1' }); loadCollection()
        setNotice('That card was already gone from your collection, so no sale was recorded.')
        return
      }
      if (!res.ok || !data || !data.success) throw new Error(data?.error || `Could not save the sale (error ${res.status}). Please try again.`)
      setSellingItem(null)
      setSellForm({ sale_price: '', platform: '', notes: '', quantity: '1' })
      loadCollection()
      if (have > 1) setNotice(`Sold ${data.sold} of ${have}. ${data.left > 0 ? `${data.left} still in your collection, with the price you paid.` : 'None left in your collection.'}`)
    } catch (e) {
      setSellError(e instanceof TypeError ? 'Could not reach the server. Check your connection and try again.' : e.message)
    } finally {
      setSellSaving(false)
    }
  }

  const openPricing = useCallback(item => {
    setPricingItem(item)
    setPaidInput(item.price_paid == null ? '' : String(item.price_paid))
    setPaidError('')
  }, [])

  async function savePricePaid(e) {
    e.preventDefault()
    const raw = paidInput.trim()
    setSavingPaid(true)
    setPaidError('')
    try {
      const res = await apiFetch(`/update-price-paid/${pricingItem.collection_id}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ price_paid: raw === '' ? null : raw }),
      })
      const data = await res.json()
      if (!data.success) throw new Error(data.error || 'Could not save the price.')
      setPricingItem(null)
      loadCollection()
    } catch (err) {
      setPaidError(err.message || 'Could not save the price.')
    } finally {
      setSavingPaid(false)
    }
  }

  const unpriced = stats.unpriced_count || 0
  const noPrice = stats.no_price_count || 0
  const leftOut = noPrice > 0 ? `Leaves out ${noPrice} ${noPrice === 1 ? 'card' : 'cards'} with no recent sales` : undefined
  // Once the last missing price is added the filter has nothing to show, so fall back to everything
  const base = useMemo(() => (onlyUnpriced && unpriced > 0 ? items.filter(i => i.price_paid == null) : items), [items, onlyUnpriced, unpriced])
  const shown = useMemo(() => filterAndSort(base, { query, set: setFilter, condition: condFilter, sort }), [base, query, setFilter, condFilter, sort])
  const filtering = Boolean(query.trim() || setFilter || condFilter || (onlyUnpriced && unpriced > 0))
  const totals = viewTotals(shown)
  const setNames = [...new Set(items.map(i => i.set_name).filter(Boolean))].sort((a, b) => a.localeCompare(b))
  const shownIds = shown.map(i => i.collection_id)
  const allShownSelected = shownIds.length > 0 && shownIds.every(id => selected.has(id))
  const toggleOne = useCallback(id => setSelected(prev => { const n = new Set(prev); n.has(id) ? n.delete(id) : n.add(id); return n }), [])
  const toggleAllShown = useCallback(() => setSelected(prev => (shown.length > 0 && shown.every(i => prev.has(i.collection_id)) ? new Set() : new Set(shown.map(i => i.collection_id)))), [shown])
  const clearFilters = () => { setQuery(''); setSetFilter(''); setCondFilter(''); setOnlyUnpriced(false) }

  function exportCsv() {
    const rows = selected.size ? shown.filter(i => selected.has(i.collection_id)) : shown
    setNotice(downloadCsv(rows) ? `Saved ${rows.length} ${rows.length === 1 ? 'card' : 'cards'} to a spreadsheet file.` : "Your browser wouldn't save the file.")
  }

  async function saveBulk(e) {
    e.preventDefault()
    const body = { ids: [...selected] }
    if (bulk.condition) {
      const { condition, sign } = splitPick(bulk.condition)       // 'Lightly played plus' goes as Lightly played + a sign; plain Lightly played clears an old sign
      body.condition = condition
      if (sign) body.sign = sign
    }
    if (bulk.clearPaid) body.price_paid = null
    else if (bulk.paid.trim() !== '') body.price_paid = bulk.paid.trim()
    if (!('condition' in body) && !('price_paid' in body)) { setBulkError('Pick a condition or enter a price to change.'); return }
    setBulkSaving(true)
    setBulkError('')
    try {
      const res = await apiFetch('/bulk-update-collection', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      const data = await res.json()
      if (!data.success) throw new Error(data.error || 'Could not save the changes.')
      setBulkOpen(false)
      setBulk({ condition: '', paid: '', clearPaid: false })
      setNotice(`Updated ${data.updated} ${data.updated === 1 ? 'card' : 'cards'}.`)
      loadCollection()
    } catch (err) {
      setBulkError(err.message || 'Could not save the changes.')
    } finally {
      setBulkSaving(false)
    }
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-4 mb-6">
        <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Collection</h1>
        <div className="flex items-center gap-2">
          <button type="button" onClick={() => setQuickAdd(true)} className={btn.primary}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" className="w-4 h-4" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
            Add cards
          </button>
          {items.length > 0 && <button type="button" onClick={exportCsv} className={btn.secondary}>Export CSV</button>}
          <ShareManager />
        </div>
      </div>
      <p role="status" aria-live="polite" className={notice ? 'mb-4 text-sm text-chalk-soft' : 'sr-only'}>{notice}</p>

      <div className="mb-5 sm:mb-8">
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 sm:gap-4">
          <Stat label="Value" value={money(stats.total_value)} note={leftOut} />
          <Stat label="Paid" value={money(stats.total_paid)} />
          <Stat label="Unrealized P&L" value={signedMoney(stats.unrealized_pnl)} valueClass={upDown(stats.unrealized_pnl)}
            className="col-span-2 sm:col-span-1"
            note={unpriced > 0 || noPrice > 0 ? `Only cards with a price paid${noPrice > 0 ? ' and a recent price' : ''}` : undefined} />
        </div>

        {unpriced > 0 && (
          <p className="mt-3 text-sm text-chalk-soft">
            {unpriced === 1 ? '1 card has' : `${unpriced} cards have`} no price paid, so {unpriced === 1 ? "it's" : "they're"} left out of Paid and P&L.{' '}
            <button type="button" onClick={() => setOnlyUnpriced(v => !v)} aria-pressed={onlyUnpriced}
              className="py-1 font-semibold text-chalk underline underline-offset-2">
              {onlyUnpriced ? 'Show all cards' : unpriced === 1 ? 'Add its price' : 'Add their prices'}
            </button>
          </p>
        )}
      </div>

      {loading ? (
        <div className="h-64 rounded-panel shimmer" aria-hidden="true" />
      ) : items.length === 0 ? (
        <div className="glass rounded-panel text-center py-16 px-6">
          <p className="font-semibold">No cards in your collection yet.</p>
          <p className="text-sm text-chalk-soft mt-1">Search for your cards and add them, a few at a time or a whole binder page.</p>
          <button type="button" onClick={() => setQuickAdd(true)} className={`${btn.primary} mt-4`}>Add cards</button>
        </div>
      ) : (
        <>
        <div className="mb-4 grid grid-cols-2 lg:grid-cols-[minmax(0,2fr)_repeat(3,minmax(0,1fr))] gap-3">
          <div className="col-span-2 lg:col-span-1">
            <label htmlFor="coll-search" className="sr-only">Search your cards</label>
            <input id="coll-search" type="search" value={query} onChange={e => setQuery(e.target.value)}
              placeholder="Search your cards" className={field} autoComplete="off" />
          </div>
          <div>
            <label htmlFor="coll-set" className="sr-only">Filter by set</label>
            <select id="coll-set" value={setFilter} onChange={e => setSetFilter(e.target.value)} className={field}>
              <option value="">All sets</option>
              {setNames.map(n => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="coll-cond" className="sr-only">Filter by condition</label>
            <select id="coll-cond" value={condFilter} onChange={e => setCondFilter(e.target.value)} className={field}>
              <option value="">All conditions</option>
              {conditionOptions(user?.condition_signs).map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
          </div>
          <div className="col-span-2 lg:col-span-1">
            <label htmlFor="coll-sort" className="sr-only">Sort by</label>
            <select id="coll-sort" value={sort} onChange={e => setSort(e.target.value)} className={field}>
              {SORTS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
        </div>

        <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-chalk-soft">
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input type="checkbox" checked={allShownSelected} onChange={toggleAllShown} className="w-4 h-4 accent-chalk" />
            <span>Select all {shown.length}</span>
          </label>
          <span className="tabular-nums">
            {filtering ? `Showing ${totals.count} of ${items.length}` : `${items.length} ${items.length === 1 ? 'card' : 'cards'}`}
            {filtering && shown.length > 0 && <>, worth {money(totals.value)}{totals.noPrice > 0 && ` (${totals.noPrice} with no recent sales left out)`}</>}
          </span>
          {filtering && <button type="button" onClick={clearFilters} className="font-semibold text-chalk underline underline-offset-2">Clear filters</button>}
        </div>

        {selected.size > 0 && (
          <div role="region" aria-label="Selected cards" className="mb-4 glass rounded-panel px-4 py-3 flex flex-wrap items-center gap-3">
            <span className="font-semibold text-sm">{selected.size} selected</span>
            <button type="button" onClick={() => { setBulkError(''); setBulkOpen(true) }} className={btn.primary}>Edit selected</button>
            <button type="button" onClick={exportCsv} className={btn.secondary}>Export selected</button>
            <button type="button" onClick={() => setSelected(new Set())} className="text-sm font-semibold underline underline-offset-2">Clear selection</button>
          </div>
        )}

        {shown.length === 0 ? (
          <div className="glass rounded-panel text-center py-12 px-6">
            <p className="font-semibold">No cards match.</p>
            <p className="text-sm text-chalk-soft mt-1">Try a shorter search, or another set or condition.</p>
            <button type="button" onClick={clearFilters} className={`${btn.secondary} mt-4`}>Clear filters</button>
          </div>
        ) : (
        <div className="glass rounded-panel overflow-hidden">
          {/* Only the layout that is showing is drawn (the 8-column table needs a laptop-wide screen, 1024px and up; below that, stacked rows) */}
          {wide
            ? <CardTable shown={shown} selected={selected} onToggle={toggleOne} allSelected={allShownSelected} onToggleAll={toggleAllShown} onSell={startSell} onPricing={openPricing} onRemove={removeItem} />
            : <CardList shown={shown} selected={selected} onToggle={toggleOne} onSell={startSell} onPricing={openPricing} onRemove={removeItem} />}
        </div>
        )}
        </>
      )}

      {quickAdd && <QuickAdd onClose={() => setQuickAdd(false)} onAdded={loadCollection} />}

      {bulkOpen && (
        <Modal title="Edit selected cards" subtitle={`${selected.size} ${selected.size === 1 ? 'card' : 'cards'}`} onClose={() => setBulkOpen(false)}>
          <form onSubmit={saveBulk} noValidate>
            <label htmlFor="bulk-cond" className={label}>Condition</label>
            <select id="bulk-cond" value={bulk.condition} onChange={e => setBulk({ ...bulk, condition: e.target.value })} className={field}>
              <option value="">Keep each card's condition</option>
              {conditionOptions(user?.condition_signs).map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
            <label htmlFor="bulk-paid" className={`${label} mt-4`}>Price paid for each card</label>
            <MoneyInput id="bulk-paid" placeholder="Leave empty to keep" word="price paid"
              value={bulk.paid} disabled={bulk.clearPaid} onChange={e => setBulk({ ...bulk, paid: e.target.value })} />
            <label className="mt-3 inline-flex items-center gap-2 text-sm cursor-pointer">
              <input type="checkbox" checked={bulk.clearPaid} onChange={e => setBulk({ ...bulk, clearPaid: e.target.checked })} className="w-4 h-4 accent-chalk" />
              Clear the price paid (unknown)
            </label>
            {bulkError && <p role="alert" className="text-sm text-down-bright font-semibold mt-3">{bulkError}</p>}
            <div className="flex gap-3 mt-6">
              <button type="button" onClick={() => setBulkOpen(false)} className={`${btn.secondary} flex-1`}>Cancel</button>
              <button type="submit" disabled={bulkSaving} className={`${btn.primary} flex-1`}>{bulkSaving ? 'Saving…' : 'Save changes'}</button>
            </div>
          </form>
        </Modal>
      )}

      {pricingItem && (
        <Modal title="Price paid" subtitle={`${pricingItem.name}, ${pricingItem.set_name}`} onClose={() => setPricingItem(null)}>
          <form onSubmit={savePricePaid} noValidate>
            <label htmlFor="paid-price" className={label}>What you paid for one card</label>
            <MoneyInput id="paid-price" placeholder="e.g. 12.50" word="price paid"
              value={paidInput} onChange={e => setPaidInput(e.target.value)} describedBy="paid-help" />
            <p id="paid-help" className="text-xs text-chalk-soft mt-2">
              {stats.zero_means_unknown
                ? "Leave it empty if you don't know. It stays out of P&L until you add it."
                : "Leave it empty if you don't know. Enter 0 if it was free (a gift or a pack pull)."}
            </p>
            {paidError && <p role="alert" className="text-sm text-down-bright font-semibold mt-2">{paidError}</p>}
            <div className="flex gap-3 mt-6">
              <button type="button" onClick={() => setPricingItem(null)} className={`${btn.secondary} flex-1`}>Cancel</button>
              <button type="submit" disabled={savingPaid} className={`${btn.primary} flex-1`}>{savingPaid ? 'Saving…' : 'Save'}</button>
            </div>
          </form>
        </Modal>
      )}

      {sellingItem && (
        <Modal title="Mark as sold" subtitle={`${sellingItem.name}, ${sellingItem.set_name}`} onClose={() => { if (!sellSaving) setSellingItem(null) }}>
          <div className="space-y-4">
            {Number(sellingItem.quantity) > 1 && (
              <div>
                <label htmlFor="sell-qty" className={label}>How many did you sell? (you have {sellingItem.quantity})</label>
                <input id="sell-qty" type="text" inputMode="numeric" autoComplete="off" value={sellForm.quantity}
                  onChange={e => setSellForm({ ...sellForm, quantity: e.target.value })} className={field} />
              </div>
            )}
            <div>
              <label htmlFor="sell-price" className={label}>{Number(sellingItem.quantity) > 1 ? 'Sale price per card' : 'Sale price'}</label>
              <input id="sell-price" type="text" inputMode="decimal" autoComplete="off" placeholder="0.00" value={sellForm.sale_price}
                aria-invalid={sellError ? 'true' : undefined} aria-describedby={sellError ? 'sell-error' : undefined}
                onChange={e => setSellForm({ ...sellForm, sale_price: e.target.value })} className={field} />
              {(() => {
                const r = parseSalePrice(sellForm.sale_price)
                if (r.value === undefined) return null
                const n = /^\d+$/.test(String(sellForm.quantity).trim()) ? parseInt(sellForm.quantity, 10) : 1
                const many = Number(sellingItem.quantity) > 1 && n > 1 && n <= Number(sellingItem.quantity)
                return <p className="text-sm text-chalk-soft mt-1" data-testid="sell-preview">{many ? `${n} cards at ${moneyPreview(r.value)} = ${moneyPreview(r.value * n)}` : `Sale price: ${moneyPreview(r.value)}`}</p>
              })()}
            </div>
            <div>
              <label htmlFor="sell-platform" className={label}>Platform</label>
              <input id="sell-platform" type="text" placeholder="eBay, TCGPlayer, local…" value={sellForm.platform}
                onChange={e => setSellForm({ ...sellForm, platform: e.target.value })} className={field} />
            </div>
            <div>
              <label htmlFor="sell-notes" className={label}>Notes (optional)</label>
              <textarea id="sell-notes" rows="3" placeholder="Anything to remember about this sale" value={sellForm.notes}
                onChange={e => setSellForm({ ...sellForm, notes: e.target.value })} className={field} />
            </div>
          </div>
          <div aria-live="polite">{sellError && <p id="sell-error" role="alert" className="text-sm text-down-bright mt-4" data-testid="sell-error">{sellError}</p>}</div>
          <div className="flex gap-3 mt-6">
            <button type="button" onClick={() => setSellingItem(null)} disabled={sellSaving} className={`${btn.secondary} flex-1`}>Cancel</button>
            <button type="button" onClick={markSold} disabled={sellSaving} className={`${btn.primary} flex-1`}>{sellSaving ? 'Saving…' : 'Confirm sale'}</button>
          </div>
        </Modal>
      )}

      <SealedHoldings />
    </>
  )
}

export default Collection
