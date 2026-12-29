import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch } from '../config'
import { chip, field, money } from '../components/ui'
import SealedImage from '../components/SealedImage'
import { KINDS, kindLabel } from '../components/sealedKinds'
import EmptyState from '../components/EmptyState'

const CHIPS = ['booster_box', 'elite_trainer_box', 'booster_bundle', 'blister', 'tin', 'collection_box']

function Sealed() {
  const [q, setQ] = useState('')
  const [kind, setKind] = useState('')
  const [state, setState] = useState({ key: null, results: [], available: true })

  useEffect(() => {
    const key = `${q.trim()}|${kind}`
    const timer = setTimeout(() => {
      const params = new URLSearchParams()
      if (q.trim()) params.set('q', q.trim())
      if (kind) params.set('kind', kind)
      apiFetch(`/sealed/search?${params}`)
        .then(r => r.json())
        .then(d => setState({ key, results: d.results || [], available: d.available !== false, limited: d.code === 'browse_limit' }))
        .catch(() => setState({ key, results: [], available: true, failed: true }))
    }, q ? 250 : 0)
    return () => clearTimeout(timer)
  }, [q, kind])

  const loading = state.key !== `${q.trim()}|${kind}`

  return (
    <>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Sealed products</h1>
      <p className="text-chalk-soft mt-2 mb-6">Booster boxes, Elite Trainer Boxes, bundles, tins and more, with their market price.</p>

      <label htmlFor="sealed-search" className="sr-only">Search sealed products</label>
      <input id="sealed-search" type="search" value={q} onChange={e => setQ(e.target.value)} className={`${field} mb-4`}
        placeholder="Try “delta reign booster box”" autoComplete="off" />
      <div className="flex flex-wrap gap-1.5 mb-6" role="group" aria-label="Kind of product">
        <button type="button" aria-pressed={kind === ''} className={chip(kind === '')} onClick={() => setKind('')}>All</button>
        {CHIPS.map(k => (
          <button key={k} type="button" aria-pressed={kind === k} className={chip(kind === k)} onClick={() => setKind(k)}>{KINDS[k]}</button>
        ))}
      </div>

      {loading ? (
        <div className="h-64 rounded-panel shimmer" aria-hidden="true" />
      ) : !state.available ? (
        <EmptyState title="Sealed products aren't ready yet">They will show up here as soon as the site finishes loading them. Try again soon.</EmptyState>
      ) : state.failed ? (
        <EmptyState title="Couldn't load products">Check your connection and try again.</EmptyState>
      ) : state.limited ? null : state.results.length === 0 ? (
        <EmptyState title="Nothing found">Try fewer words, or pick “All”. Sealed products are listed by their set name, like “Delta Reign”.</EmptyState>
      ) : (
        <ul className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4" aria-live="polite">
          {state.results.map(p => (
            <li key={p.id}>
              <Link to={`/sealed/${p.id}`} className="flex items-center gap-4 h-full glass rounded-panel p-4 hover:bg-chalk/10 transition-colors">
                <SealedImage src={p.image_url} alt="" className="w-20" />
                <span className="min-w-0 flex-1">
                  <span className="block font-semibold leading-snug">{p.name}</span>
                  <span className="block text-xs text-chalk-soft truncate mt-0.5">{p.set_name}, {kindLabel(p.kind)}</span>
                  <span className="block mt-2 font-bold tabular-nums">
                    {p.price == null ? <span className="font-semibold text-chalk-soft text-sm">No price yet</span> : money(p.price)}
                    {p.price != null && p.low_data && <span className="ml-2 text-xs font-semibold text-chalk-soft">Low data</span>}
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

export default Sealed
