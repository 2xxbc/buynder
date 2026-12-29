import { useState, useEffect, useCallback } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { apiFetch } from '../config'
import { field, money } from '../components/ui'
import CardImage from '../components/CardImage'
import SealedImage from '../components/SealedImage'
import { kindLabel } from '../components/sealedKinds'
import EmptyState from '../components/EmptyState'
import { niceDate } from '../components/niceDate'

const SORTS = [
  { value: 'best', label: 'Best match' },
  { value: 'selling', label: 'Best selling' },
  { value: 'price_high', label: 'Price high to low' },
  { value: 'price_low', label: 'Price low to high' },
  { value: 'name', label: 'Name A to Z' },
  { value: 'number', label: 'Card number' },
]

function Price({ value }) {
  return value == null
    ? <span className="text-sm font-semibold text-chalk-soft">No price yet</span>
    : <span className="font-bold tabular-nums">{money(value)}</span>
}

function Singles({ slug, q, sort }) {
  const [state, setState] = useState({ key: null, cards: [], total: 0, more: false, failed: false, notFound: false })
  const [busy, setBusy] = useState(false)
  const key = `${slug}|${q}|${sort}`

  useEffect(() => {
    let live = true
    const p = new URLSearchParams({ sort, limit: '48' })
    if (q) p.set('q', q)
    apiFetch(`/sets/${encodeURIComponent(slug)}/cards?${p}`)
      .then(async r => ({ status: r.status, d: await r.json() }))
      .then(({ status, d }) => live && setState({ key, cards: d.cards || [], total: d.total || 0, more: !!d.has_more,
        failed: status >= 500, notFound: status === 404, limited: status === 429 }))
      .catch(() => live && setState({ key, cards: [], total: 0, more: false, failed: true, notFound: false }))
    return () => { live = false }
  }, [key, slug, q, sort])

  const loadMore = useCallback(() => {
    setBusy(true)
    const p = new URLSearchParams({ sort, limit: '48', offset: String(state.cards.length) })
    if (q) p.set('q', q)
    apiFetch(`/sets/${encodeURIComponent(slug)}/cards?${p}`).then(r => r.json())
      .then(d => setState(s => (d.error ? s : { ...s, cards: [...s.cards, ...(d.cards || [])], more: !!d.has_more, total: d.total ?? s.total })))
      .catch(() => setState(s => ({ ...s, failed: true })))
      .finally(() => setBusy(false))
  }, [slug, q, sort, state.cards.length])

  if (state.key !== key) return <div className="h-64 rounded-panel shimmer" aria-hidden="true" />
  if (state.failed) return <EmptyState title="Couldn't load the cards">Check your connection and try again.</EmptyState>
  if (state.limited) return null   // the notice at the top of the page says why
  if (state.cards.length === 0) {
    return <EmptyState title={q ? 'No card matches' : 'No cards in this set yet'}>
      {q ? 'Try fewer words, or clear the search.' : 'We have no single cards for this set yet. Check the Sealed products tab.'}</EmptyState>
  }
  return (
    <>
      <p className="text-sm text-chalk-soft mb-4" aria-live="polite" data-testid="singles-total">
        {q ? `${state.total.toLocaleString()} found` : `${state.total.toLocaleString()} printings`}, showing {state.cards.length.toLocaleString()}
      </p>
      <ul className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-3" data-testid="singles-list">
        {state.cards.map(c => (
          <li key={c.id}>
            <Link to={`/card/${c.id}`} className="flex flex-col h-full glass rounded-panel p-3 hover:bg-chalk/10 transition-colors">
              <CardImage src={c.image_url} alt="" className="w-full self-center" />
              <span className="block font-semibold text-sm leading-snug mt-2 break-words">{c.name}</span>
              <span className="block text-xs text-chalk-soft mt-0.5">
                {c.number || 'No number'}{c.rarity ? `, ${c.rarity}` : ''}
              </span>
              {c.variant && <span className="block text-xs text-chalk-soft">{c.variant}</span>}
              <span className="block mt-auto pt-2"><Price value={c.price} /></span>
            </Link>
          </li>
        ))}
      </ul>
      {state.more && (
        <div className="text-center mt-6">
          <button type="button" onClick={loadMore} disabled={busy} className="inline-flex items-center justify-center rounded-full border border-chalk/15 text-chalk font-semibold px-5 py-3 hover:bg-chalk/5 disabled:opacity-50">
            {busy ? 'Loading…' : 'Show more cards'}
          </button>
        </div>
      )}
    </>
  )
}

function Sealed({ sealedSlug }) {
  const [state, setState] = useState({ key: null, results: [], more: false, failed: false })
  const [busy, setBusy] = useState(false)
  const page = useCallback(offset => apiFetch(`/sealed/search?set=${encodeURIComponent(sealedSlug)}&limit=48&offset=${offset}`)
    .then(async r => ({ status: r.status, d: await r.json() })), [sealedSlug])

  useEffect(() => {
    let live = true
    if (!sealedSlug) return undefined
    page(0)
      .then(({ status, d }) => live && setState({ key: sealedSlug, results: d.results || [], more: !!d.has_more, failed: status >= 500, limited: status === 429 }))
      .catch(() => live && setState({ key: sealedSlug, results: [], more: false, failed: true }))
    return () => { live = false }
  }, [sealedSlug, page])

  function loadMore() {
    setBusy(true)
    page(state.results.length)
      .then(({ d }) => setState(s => (d.error ? s : { ...s, results: [...s.results, ...(d.results || [])], more: !!d.has_more })))
      .catch(() => setState(s => ({ ...s, failed: true })))
      .finally(() => setBusy(false))
  }

  if (!sealedSlug) return <EmptyState title="No sealed products for this set">We don't have any boxes, bundles or tins listed for it yet.</EmptyState>
  if (state.key !== sealedSlug) return <div className="h-48 rounded-panel shimmer" aria-hidden="true" />
  if (state.failed) return <EmptyState title="Couldn't load the products">Check your connection and try again.</EmptyState>
  if (state.limited) return null
  if (state.results.length === 0) return <EmptyState title="No sealed products for this set">We don't have any boxes, bundles or tins listed for it yet.</EmptyState>
  return (
    <>
    <ul className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4" data-testid="sealed-list">
      {state.results.map(p => (
        <li key={p.id}>
          <Link to={`/sealed/${p.id}`} className="flex items-center gap-4 h-full glass rounded-panel p-4 hover:bg-chalk/10 transition-colors">
            <SealedImage src={p.image_url} alt="" className="w-20" />
            <span className="min-w-0 flex-1">
              <span className="block font-semibold leading-snug">{p.name}</span>
              <span className="block text-xs text-chalk-soft mt-0.5">{kindLabel(p.kind)}</span>
              <span className="block mt-2"><Price value={p.price} />{p.price != null && p.low_data && <span className="ml-2 text-xs font-semibold text-chalk-soft">Low data</span>}</span>
            </span>
          </Link>
        </li>
      ))}
    </ul>
    {state.more && (
      <div className="text-center mt-6">
        <button type="button" onClick={loadMore} disabled={busy} className="inline-flex items-center justify-center rounded-full border border-chalk/15 text-chalk font-semibold px-5 py-3 hover:bg-chalk/5 disabled:opacity-50">
          {busy ? 'Loading…' : 'Show more products'}
        </button>
      </div>
    )}
    </>
  )
}

function SetPage() {
  const { slug } = useParams()
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') === 'sealed' ? 'sealed' : 'singles'
  const q = params.get('q') || ''
  const asked = params.get('sort')
  // Best match only means something with a search typed; without one the order is card number
  const sort = (!q && (!asked || asked === 'best')) ? 'number' : (asked || 'best')
  const [text, setText] = useState(q)
  const [info, setInfo] = useState({ slug: null, set: null, missing: false })

  const update = useCallback((changes, replace = false) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)))
    setParams(next, { replace })
  }, [params, setParams])

  useEffect(() => {
    if (text.trim() === q.trim()) return
    const t = setTimeout(() => update({ q: text.trim() }, true), 250)
    return () => clearTimeout(t)
  }, [text, q, update])
  // Back / a shared link changes the address: show its search in the box
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { setText(t => (t.trim() === q ? t : q)) }, [q])

  useEffect(() => {
    let live = true
    apiFetch(`/sets/${encodeURIComponent(slug)}/cards?limit=1`)
      .then(async r => ({ status: r.status, d: await r.json() }))
      .then(({ status, d }) => live && setInfo({ slug, set: d.set || null, missing: status === 404, limited: status === 429 }))
      .catch(() => live && setInfo({ slug, set: null, missing: false }))
    return () => { live = false }
  }, [slug])

  if (info.slug !== slug) return <div className="h-64 rounded-panel shimmer" aria-hidden="true" />
  if (info.missing) {
    return <EmptyState title="We couldn't find that set" actions={[{ to: '/sets', label: 'See all sets' }]}>The address may be old or mistyped.</EmptyState>
  }
  if (info.limited) return null
  const set = info.set
  return (
    <>
      <p className="mb-3"><Link to="/sets" className="inline-flex items-center py-2 text-sm font-semibold text-chalk-soft hover:text-chalk">← All sets</Link></p>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">{set ? set.name : slug}</h1>
      {set && (
        <p className="text-chalk-soft mt-2 mb-6">
          {set.cards > 0 ? `${set.cards.toLocaleString()} cards, ${set.printings.toLocaleString()} printings` : 'No cards yet'}
          {set.sealed > 0 && `, ${set.sealed.toLocaleString()} sealed products`}
          {', '}{set.released ? `Released ${niceDate(set.released)}` : 'Release date unknown'}
        </p>
      )}

      <div className="inline-flex gap-1 p-1 rounded-full glass mb-6" role="tablist" aria-label="What to show">
        {[['singles', 'Singles'], ['sealed', 'Sealed products']].map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => update({ tab: id === 'singles' ? '' : id })}
            className={`px-4 py-2 rounded-full text-sm font-semibold whitespace-nowrap transition-colors ${tab === id ? 'bg-chalk text-stage' : 'text-chalk-soft hover:text-chalk'}`}>
            {label}
          </button>
        ))}
      </div>

      {tab === 'singles' ? (
        <>
          <div className="flex flex-col sm:flex-row gap-3 mb-4">
            <label htmlFor="set-search" className="sr-only">Search this set</label>
            <input id="set-search" type="search" value={text} onChange={e => setText(e.target.value)} className={`${field} sm:flex-1`}
              placeholder="Search name, number or rarity" autoComplete="off" />
            <label htmlFor="set-sort" className="sr-only">Sort by</label>
            <select id="set-sort" value={sort} onChange={e => update({ sort: e.target.value })} className={`${field} sm:w-56`}>
              {SORTS.filter(s => s.value !== 'best' || q).map(s => <option key={s.value} value={s.value}>{s.label}</option>)}
            </select>
          </div>
          <Singles slug={slug} q={q} sort={sort} />
        </>
      ) : (
        <Sealed sealedSlug={set?.sealed_slug || null} />
      )}
    </>
  )
}

export default SetPage
