import { useState, useEffect } from 'react'
import { Link, useParams } from 'react-router-dom'
import { apiFetch } from '../config'
import CardImage from '../components/CardImage'
import CardLink from '../components/CardLink'
import { money, conditionLabel } from '../components/ui'

// A friend's collection and watchlist, read-only, only the parts they chose to share
function FriendView() {
  const { id } = useParams()
  const [coll, setColl] = useState(undefined)   // undefined = loading, null = not shared
  const [watch, setWatch] = useState(undefined)

  useEffect(() => {
    const get = path => (path ? apiFetch(path).then(r => (r.ok ? r.json() : null)).catch(() => null) : Promise.resolve(null))
    // Ask only for what this friend shares (the friends list says which), so nothing 404s on a normal visit
    get('/friends').then(list => {
      const f = (list?.friends || []).find(x => String(x.id) === String(id))
      get(f?.shares_collection ? `/friends/${id}/collection` : null).then(setColl)
      get(f?.shares_watchlist ? `/friends/${id}/watchlist` : null).then(setWatch)
    })
  }, [id])

  if (coll === undefined || watch === undefined) return <div className="h-48 rounded-panel shimmer" aria-hidden="true" />
  const name = coll?.username || watch?.username
  if (!coll && !watch) {
    return (
      <div className="text-center py-16">
        <h1 className="font-display text-2xl font-semibold">Nothing to see here</h1>
        <p className="mt-2 text-chalk-soft">This person isn't your friend, or hasn't chosen to share anything with friends.</p>
        <Link to="/friends" className="inline-block mt-4 font-semibold underline underline-offset-4">Back to Friends</Link>
      </div>
    )
  }

  return (
    <>
      <Link to="/friends" className="inline-block py-2 text-sm text-chalk-soft underline underline-offset-4">All friends</Link>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight mt-2 mb-6">{name}</h1>

      {coll && (
        <section aria-labelledby="fc" className="mb-8">
          <h2 id="fc" className="font-semibold mb-1">Collection</h2>
          <p className="text-sm text-chalk-soft mb-3">
            Worth {money(coll.total_value)}{coll.no_price_count > 0 && ` (${coll.no_price_count} cards with no recent sales left out)`}
          </p>
          {coll.items.length === 0 ? <p className="text-sm text-chalk-soft">No cards yet.</p> : (
            <ul className="glass rounded-panel divide-y divide-chalk/10">
              {coll.items.map((c, i) => (
                <li key={i} className="p-4 flex gap-3">
                  <CardLink id={c.poketrace_id} picture className="shrink-0 self-start"><CardImage src={c.image_url} alt={c.poketrace_id ? '' : c.name} className="w-14" /></CardLink>
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold truncate"><CardLink id={c.poketrace_id}>{c.name}</CardLink></p>
                    <p className="text-sm text-chalk-soft truncate">{c.set_name}</p>
                    <p className="text-xs text-chalk-soft mt-1">{conditionLabel(c.card_condition, c.condition_sign)}, qty {c.quantity}</p>
                  </div>
                  <p className="tabular-nums text-sm self-center">{c.current_price == null ? <span className="text-chalk-soft">No recent sales</span> : money(c.total_value)}</p>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {watch && (
        <section aria-labelledby="fw">
          <h2 id="fw" className="font-semibold mb-3">Watchlist</h2>
          {watch.cards.length === 0 ? <p className="text-sm text-chalk-soft">No cards yet.</p> : (
            <ul className="glass rounded-panel divide-y divide-chalk/10">
              {watch.cards.map((c, i) => (
                <li key={i} className="p-4 flex gap-3">
                  <CardLink id={c.poketrace_id} picture className="shrink-0 self-start"><CardImage src={c.image_url} alt={c.poketrace_id ? '' : c.name} className="w-14" /></CardLink>
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold truncate"><CardLink id={c.poketrace_id}>{c.name}</CardLink></p>
                    <p className="text-sm text-chalk-soft truncate">{c.set_name}</p>
                  </div>
                  <p className="tabular-nums text-sm self-center">{money(c.latest_price)}</p>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </>
  )
}

export default FriendView
