import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch } from '../config'
import Change from './Change'

// A small card on the home page for the newest weekly edition. Shows nothing until there is one.
export default function WeeklyTeaser() {
  const [ed, setEd] = useState(null)
  useEffect(() => {
    let live = true
    apiFetch('/weekly/latest').then(r => r.json()).then(d => live && setEd(d.edition || null)).catch(() => {})
    return () => { live = false }
  }, [])
  if (!ed || (!ed.gainers.length && !ed.drops.length)) return null
  const up = ed.gainers[0]
  const down = ed.drops[0]
  return (
    <section aria-labelledby="weekly-teaser" className="mb-14 md:mb-20" data-testid="weekly-teaser">
      <Link to={`/weekly/${ed.slug}`} className="block glass rounded-panel p-5 md:p-6 hover:bg-chalk/10 transition-colors">
        <h2 id="weekly-teaser" className="font-display text-xl md:text-2xl font-semibold">This week's price movers</h2>
        <p className="text-sm text-chalk-soft mt-1">{ed.stats.window_from} to {ed.stats.window_to}, {ed.gainers.length} gainers and {ed.drops.length} drops, with the numbers behind each</p>
        <p className="mt-3 text-sm flex flex-wrap gap-x-6 gap-y-1">
          {up && <span>Biggest gain: <strong>{up.name}</strong> <Change value={up.change_pct} /></span>}
          {down && <span>Biggest drop: <strong>{down.name}</strong> <Change value={down.change_pct} /></span>}
        </p>
        <span className="inline-block mt-3 text-sm font-semibold underline underline-offset-4">Read the weekly article</span>
      </Link>
    </section>
  )
}
