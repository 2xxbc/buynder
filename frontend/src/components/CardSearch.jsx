import { useState, useEffect, useId } from 'react'
import { apiFetch } from '../config'
import CardImage from './CardImage'
import { field } from './ui'
import useDismiss from './useDismiss'

// Search box that calls onAdd(card) when a result is picked
export default function CardSearch({ onAdd }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState([])
  const [searching, setSearching] = useState(false)
  const [open, setOpen] = useState(false)
  const boxRef = useDismiss(open, () => setOpen(false))
  const inputId = useId()

  // Short queries clear right away; longer ones search after a pause
  function onQueryChange(value) {
    setQuery(value)
    setOpen(true)
    if (value.length < 2) { setResults([]); setSearching(false) }
    else setSearching(true)
  }

  useEffect(() => {
    if (query.length < 2) return
    const timeout = setTimeout(() => {
      apiFetch(`/poketrace-search/${encodeURIComponent(query)}`)
        .then(res => res.json())
        .then(data => { setResults(data.results || []); setSearching(false) })
        .catch(() => setSearching(false))
    }, 400)
    return () => clearTimeout(timeout)
  }, [query])

  function choose(r) {
    onAdd({
      poketrace_id: r.poketrace_id,
      name: r.name,
      set_name: r.set_name,
      image: r.image,
      display_price: r.display_price,
    })
    setQuery('')
    setResults([])
  }

  return (
    <div ref={boxRef} className="relative">
      <label htmlFor={inputId} className="sr-only">Search a card to add</label>
      <input
        id={inputId}
        type="text"
        value={query}
        onChange={e => onQueryChange(e.target.value)}
        onFocus={() => setOpen(true)}
        placeholder="Search a card to add…"
        autoComplete="off"
        className={`${field} text-sm pr-11`}
      />
      {query && (
        <button type="button" aria-label="Clear search"
          onClick={() => { onQueryChange(''); document.getElementById(inputId)?.focus() }}
          className="absolute right-1.5 top-1 w-8 h-8 rounded-full flex items-center justify-center text-chalk-soft hover:text-chalk hover:bg-chalk/5 transition-colors">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="w-3.5 h-3.5" aria-hidden="true">
            <path d="M6 6l12 12M18 6 6 18" />
          </svg>
        </button>
      )}
      <p aria-live="polite" className="text-xs text-chalk-soft mt-1 empty:hidden">{searching ? 'Searching…' : ''}</p>
      {open && results.length > 0 && (
        <ul className="absolute z-20 left-0 right-0 mt-1 bg-stage-raised border border-chalk/10 rounded-[20px] max-h-64 overflow-y-auto shadow-float p-1">
          {results.map(r => (
            <li key={r.poketrace_id}>
              <button type="button" onClick={() => choose(r)}
                className="w-full text-left px-2.5 py-2 rounded-[14px] hover:bg-chalk/10 flex items-center gap-2.5">
                <CardImage src={r.image} alt="" className="w-8" />
                <span className="flex-1 min-w-0">
                  <span className="block text-sm font-semibold truncate">{r.name}</span>
                  <span className="block text-xs text-chalk-soft truncate">{r.set_name}{r.number && ` #${r.number}`}</span>
                </span>
                {r.display_price && <span className="text-xs text-chalk-soft tabular-nums">${r.display_price}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
