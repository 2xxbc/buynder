import { useState, useEffect } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { apiFetch } from '../config'
import { field } from '../components/ui'
import EmptyState from '../components/EmptyState'
import { niceDate } from '../components/niceDate'

const plural = (n, one, many) => `${n.toLocaleString()} ${n === 1 ? one : many}`

function Sets() {
  const [params, setParams] = useSearchParams()
  const urlQ = params.get('q') || ''
  const [text, setText] = useState(urlQ)
  const [state, setState] = useState({ key: null, sets: [], total: 0, failed: false })

  // The address holds the search, so Back and shared links keep it. Typing updates it after a short pause.
  useEffect(() => {
    if (text.trim() === urlQ.trim()) return
    const t = setTimeout(() => setParams(text.trim() ? { q: text.trim() } : {}, { replace: true }), 250)
    return () => clearTimeout(t)
  }, [text, urlQ, setParams])
  // Back / a shared link changes the address: show its search in the box (a keep-what-is-typed guard avoids a loop)
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { setText(t => (t.trim() === urlQ ? t : urlQ)) }, [urlQ])

  useEffect(() => {
    let live = true
    apiFetch(`/sets/list${urlQ ? `?q=${encodeURIComponent(urlQ)}` : ''}`)
      .then(r => r.json())
      .then(d => live && setState({ key: urlQ, sets: d.sets || [], total: d.total || 0, failed: !d.sets }))
      .catch(() => live && setState({ key: urlQ, sets: [], total: 0, failed: true }))
    return () => { live = false }
  }, [urlQ])

  const loading = state.key !== urlQ

  return (
    <>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Sets</h1>
      <p className="text-chalk-soft mt-2 mb-6 max-w-2xl">Browse every Pokémon set. Open one to see all of its cards, from commons to chase cards, and its sealed boxes.</p>

      <label htmlFor="sets-search" className="sr-only">Search sets</label>
      <input id="sets-search" type="search" value={text} onChange={e => setText(e.target.value)} className={`${field} mb-2`}
        placeholder="Search sets, like “evolving skies”" autoComplete="off" />
      <p className="text-sm text-chalk-soft mb-6" aria-live="polite">
        {loading ? 'Loading…' : state.failed ? '' : `${plural(state.total, 'set', 'sets')}${urlQ ? ` match “${urlQ}”` : ''}. Newest first; sets without a release date are listed A to Z after them.`}
      </p>

      {loading ? (
        <div className="h-64 rounded-panel shimmer" aria-hidden="true" />
      ) : state.failed ? (
        <EmptyState title="Couldn't load the sets">Check your connection and try again.</EmptyState>
      ) : state.sets.length === 0 ? (
        <EmptyState title="No set found">Try fewer words, or clear the search to see every set.</EmptyState>
      ) : (
        <ul className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3" data-testid="set-list">
          {state.sets.map(s => (
            <li key={s.slug}>
              <Link to={`/sets/${s.slug}`} className="block h-full glass rounded-panel p-4 hover:bg-chalk/10 transition-colors">
                <span className="block font-semibold leading-snug">{s.name}</span>
                <span className="block text-sm text-chalk-soft mt-1">
                  {s.cards > 0 ? plural(s.cards, 'card', 'cards') : 'No cards yet'}
                  {s.sealed > 0 && <>, {plural(s.sealed, 'sealed product', 'sealed products')}</>}
                </span>
                <span className="block text-xs text-chalk-soft mt-2">{s.released ? `Released ${niceDate(s.released)}` : 'Release date unknown'}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

export default Sets
