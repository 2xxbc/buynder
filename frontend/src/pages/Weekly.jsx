import { useState, useEffect } from 'react'
import { Link, useParams } from 'react-router-dom'
import { apiFetch } from '../config'
import { useAuth } from '../AuthContext'
import { money } from '../components/ui'
import CardImage from '../components/CardImage'
import Change from '../components/Change'
import EmptyState from '../components/EmptyState'
import { niceDate } from '../components/niceDate'

// Sets the tab title and the share description for this page, and puts the old ones back when you leave.
function usePageMeta(title, description) {
  useEffect(() => {
    if (!title) return undefined
    const oldTitle = document.title
    const tag = document.querySelector('meta[name="description"]')
    const oldDesc = tag?.getAttribute('content')
    document.title = `${title} | Buynder`
    if (tag && description) tag.setAttribute('content', description)
    const og = [['og:title', title], ['og:description', description]].map(([p, v]) => {
      const el = document.querySelector(`meta[property="${p}"]`)
      const old = el?.getAttribute('content')
      if (el && v) el.setAttribute('content', v)
      return () => { if (el && old != null) el.setAttribute('content', old) }
    })
    return () => {
      document.title = oldTitle
      if (tag && oldDesc != null) tag.setAttribute('content', oldDesc)
      og.forEach(undo => undo())
    }
  }, [title, description])
}

function Entry({ c, rank, owned }) {
  return (
    <li className="glass rounded-panel p-4 md:p-5" data-testid="weekly-card">
      <div className="flex gap-4">
        <Link to={`/card/${c.id}`} className="shrink-0" aria-label={`Open ${c.name}`}>
          <CardImage src={c.image_url} alt="" className="w-24 sm:w-32" />
        </Link>
        <div className="min-w-0 flex-1">
          <p className="text-xs font-bold text-chalk-soft tabular-nums">#{rank}</p>
          <h3 className="font-display text-lg font-semibold leading-snug break-words">
            <Link to={`/card/${c.id}`} className="hover:underline underline-offset-4">{c.name}</Link>
          </h3>
          <p className="text-sm text-chalk-soft">
            {c.set_name}{c.number ? `, ${c.number}` : ''}{c.rarity ? `, ${c.rarity}` : ''}{c.variant ? `, ${c.variant}` : ''}
          </p>
          {owned && <p className="inline-block mt-2 rounded-full bg-volt text-stage text-xs font-bold px-3 py-1" data-testid="you-own">You own this card</p>}
          <dl className="grid grid-cols-3 gap-2 mt-3 text-sm">
            <div><dt className="text-xs text-chalk-soft">Now</dt><dd className="font-bold tabular-nums">{money(c.price_now)}</dd></div>
            <div><dt className="text-xs text-chalk-soft">A week ago</dt><dd className="font-semibold tabular-nums">{money(c.price_before)}</dd></div>
            <div><dt className="text-xs text-chalk-soft">Change</dt><dd><Change value={c.change_pct} /></dd></div>
          </dl>
          <p className="text-xs text-chalk-soft mt-2">{c.sales_week.toLocaleString()} {c.sales_week === 1 ? 'sale' : 'sales'} this week</p>
        </div>
      </div>
      <p className="mt-4 text-chalk leading-relaxed">{c.text}</p>
    </li>
  )
}

function Section({ id, title, items, owned }) {
  return (
    <section aria-labelledby={id} className="mt-10">
      <h2 id={id} className="font-display text-xl md:text-2xl font-semibold mb-4">{title}</h2>
      {items.length === 0
        ? <p className="text-chalk-soft">No card passed our checks in this list this week.</p>
        : <ol className="grid gap-4 lg:grid-cols-2">{items.map((c, i) => <Entry key={c.id} c={c} rank={i + 1} owned={owned.has(c.id)} />)}</ol>}
    </section>
  )
}

function Weekly() {
  const { slug } = useParams()
  const { user } = useAuth()
  const [state, setState] = useState({ key: null, edition: null, failed: false, missing: false })
  const [archive, setArchive] = useState([])
  const [owned, setOwned] = useState(() => new Set())
  const key = slug || 'latest'

  useEffect(() => {
    let live = true
    apiFetch(`/weekly/${slug || 'latest'}`)
      .then(async r => ({ status: r.status, d: await r.json() }))
      .then(({ status, d }) => live && setState({ key, edition: d.edition || null, failed: status >= 500, missing: status === 404, limited: status === 429 }))
      .catch(() => live && setState({ key, edition: null, failed: true, missing: false }))
    return () => { live = false }
  }, [slug, key])

  useEffect(() => {
    let live = true
    apiFetch('/weekly/editions').then(r => r.json()).then(d => live && setArchive(d.editions || [])).catch(() => {})
    return () => { live = false }
  }, [])

  // "You own this card": the collection the other pages already load; only when logged in
  useEffect(() => {
    if (!user) return undefined
    let live = true
    apiFetch('/collection').then(r => r.json())
      .then(list => live && Array.isArray(list) && setOwned(new Set(list.map(i => i.poketrace_id).filter(Boolean))))
      .catch(() => {})
    return () => { live = false }
  }, [user])

  const ed = state.key === key ? state.edition : null
  usePageMeta(ed?.title, ed?.description)

  if (state.key !== key) return <div className="h-64 rounded-panel shimmer" aria-hidden="true" />
  if (state.limited) return null   // the notice at the top of the page says why
  if (state.failed) return <EmptyState asHeading title="Couldn't load the weekly article">Check your connection and try again.</EmptyState>
  if (!ed) {
    return <EmptyState asHeading title={state.missing ? 'We couldn\'t find that edition' : 'The first weekly article is coming'}
      actions={archive.length ? [{ to: `/weekly/${archive[0].slug}`, label: 'Read the latest' }] : [{ to: '/', label: 'Back to the market' }]}>
      {state.missing ? 'The address may be old or mistyped.' : 'A new one is written every Saturday from the week\'s price moves.'}</EmptyState>
  }
  const older = archive.filter(a => a.slug !== ed.slug)
  return (
    <article>
      <p className="text-sm font-semibold text-chalk-soft">Weekly, week ending {niceDate(ed.week_end)}</p>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight mt-1">{ed.title}</h1>
      <div className="mt-4 max-w-3xl space-y-2 text-chalk-soft">{ed.intro.map(p => <p key={p}>{p}</p>)}</div>

      <Section id="gainers" title="Biggest gainers" items={ed.gainers} owned={owned} />
      <Section id="drops" title="Biggest drops" items={ed.drops} owned={owned} />

      <p className="mt-10 rounded-panel border border-stage-line p-4 text-sm text-chalk-soft max-w-3xl" data-testid="weekly-disclaimer">{ed.disclaimer}</p>

      {older.length > 0 && (
        <nav aria-label="Earlier editions" className="mt-12">
          <h2 className="font-display text-lg font-semibold mb-3">Earlier editions</h2>
          <ul className="grid gap-2 sm:grid-cols-2">
            {older.map(a => (
              <li key={a.slug}>
                <Link to={`/weekly/${a.slug}`} className="block glass rounded-panel px-4 py-3 hover:bg-chalk/10">
                  <span className="block font-semibold text-sm">{a.title}</span>
                  <span className="block text-xs text-chalk-soft">{a.gainers} gainers, {a.drops} drops</span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      )}
    </article>
  )
}

export default Weekly
