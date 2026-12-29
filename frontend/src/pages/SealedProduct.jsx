import { useState, useEffect } from 'react'
import MoneyInput from '../components/MoneyInput'
import { Link, useParams } from 'react-router-dom'
import { Line } from 'react-chartjs-2'
import { Chart as ChartJS, CategoryScale, LinearScale, PointElement, LineElement, Tooltip } from 'chart.js'
import { apiFetch } from '../config'
import { useAuth } from '../AuthContext'
import { btn, chip, field, label, money } from '../components/ui'
import Change from '../components/Change'
import SealedImage from '../components/SealedImage'
import { kindLabel } from '../components/sealedKinds'
import EmptyState from '../components/EmptyState'

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Tooltip)

const RANGES = [{ key: '1m', label: '1 month', days: 30 }, { key: '3m', label: '3 months', days: 90 }, { key: '1y', label: '1 year', days: 365 }]
const css = (name, a = 1) => {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return a === 1 || !v.startsWith('#') ? v : `${v}${Math.round(a * 255).toString(16).padStart(2, '0')}`
}

function PriceChart({ points }) {
  const line = css('--color-chalk')
  const faint = css('--color-chalk-soft')
  const data = {
    labels: points.map(p => new Date(`${p.day}T00:00:00`).toLocaleDateString()),
    datasets: [{ label: 'Price', data: points.map(p => p.price), borderColor: line, borderWidth: 1.75, fill: false, tension: 0.25, pointRadius: 0, pointHoverRadius: 4 }],
  }
  const options = {
    responsive: true, maintainAspectRatio: false,
    animation: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? false : undefined,
    interaction: { mode: 'index', intersect: false },
    plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: { label: c => money(c.parsed.y) } } },
    scales: {
      x: { grid: { display: false }, ticks: { color: faint, maxTicksLimit: 5, maxRotation: 0 } },
      y: { grid: { color: css('--color-chalk', 0.07) }, border: { display: false }, ticks: { color: faint, maxTicksLimit: 5, callback: v => `$${v}` } },
    },
  }
  return (
    <div className="h-56 sm:h-72" role="img" aria-label={`Price chart, ${points.length} data points`}>
      <Line data={data} options={options} />
    </div>
  )
}

function AddForm({ product, user }) {
  const [qty, setQty] = useState('1')
  const [paid, setPaid] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)

  if (!user) {
    return <p className="text-sm text-chalk-soft"><Link to="/login" className="font-semibold text-chalk underline underline-offset-4">Log in</Link> or <Link to="/signup" className="font-semibold text-chalk underline underline-offset-4">create an account</Link> to add this to your collection.</p>
  }

  async function submit(e) {
    e.preventDefault()
    setBusy(true); setMsg(null)
    try {
      const res = await apiFetch('/sealed/holdings', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sealed_id: product.id, quantity: Number(qty), price_paid: paid.trim() === '' ? null : paid.trim() }),
      })
      const data = await res.json()
      if (!res.ok || !data.success) throw new Error(data.error || "Couldn't add it. Try again.")
      setMsg({ ok: true, text: 'Added to your collection.' })
    } catch (err) { setMsg({ ok: false, text: err.message }) } finally { setBusy(false) }
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-3 max-w-md">
      <div>
        <label htmlFor="sealed-qty" className={label}>How many</label>
        <input id="sealed-qty" type="number" min="1" max="10000" step="1" inputMode="numeric" required value={qty} onChange={e => setQty(e.target.value)} className={field} />
      </div>
      <div>
        <label htmlFor="sealed-paid" className={label}>Paid each ($)</label>
        <MoneyInput id="sealed-paid" value={paid} onChange={e => setPaid(e.target.value)} placeholder="Unknown" word="price paid" />
      </div>
      <div className="col-span-2 flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy} className={btn.primary}>{busy ? 'Adding…' : 'Add to collection'}</button>
        <span role="status" className={`text-sm ${msg?.ok ? 'text-up-bright' : 'text-down-bright'}`}>{msg?.text}</span>
      </div>
    </form>
  )
}

function SealedProduct() {
  const { id } = useParams()
  const { user } = useAuth()
  const [state, setState] = useState({ id: null })
  const [range, setRange] = useState('3m')

  useEffect(() => {
    let live = true
    apiFetch(`/sealed/${id}`)
      .then(async r => ({ status: r.status, body: await r.json() }))
      .then(({ status, body }) => { if (live) setState({ id, status, ...body }) })
      .catch(() => { if (live) setState({ id, status: 0 }) })
    return () => { live = false }
  }, [id])

  if (state.id !== id) return <div className="h-64 rounded-panel shimmer" aria-hidden="true" />
  if (state.status === 429) return null
  if (state.status === 404) return <EmptyState title="Product not found" actions={[{ to: '/sealed', label: 'Browse sealed products' }]}>It may have been removed.</EmptyState>
  if (!state.product) return <EmptyState title="Couldn't load this product" actions={[{ to: '/sealed', label: 'Browse sealed products' }]}>Try again in a moment.</EmptyState>

  const p = state.product
  const days = RANGES.find(r => r.key === range).days
  const history = state.history || []
  // The range counts back from the newest saved day (no clock needed, so the chart never changes by itself)
  const newest = history.length ? history[history.length - 1].day : null
  const cutoff = newest ? new Date(Date.parse(`${newest}T00:00:00Z`) - days * 86400000).toISOString().slice(0, 10) : ''
  const points = history.filter(h => h.day >= cutoff)

  return (
    <>
      <Link to="/sealed" className="text-sm font-semibold text-chalk-soft hover:text-chalk">← Sealed products</Link>
      <div className="flex flex-col sm:flex-row gap-6 mt-4">
        <SealedImage src={p.image_url} alt={p.name} className="w-48 sm:w-60" />
        <div className="min-w-0">
          <h1 className="font-display text-2xl sm:text-3xl font-semibold tracking-tight">{p.name}</h1>
          <p className="text-chalk-soft mt-1">{p.set_name}, {kindLabel(p.kind)}</p>
          <p className="mt-5 font-display text-4xl font-semibold tabular-nums">
            {p.price == null ? <span className="text-xl text-chalk-soft">No price yet</span> : money(p.price)}
          </p>
          {p.price != null && (
            <p className="text-sm text-chalk-soft mt-2 flex flex-wrap gap-x-4 gap-y-1">
              {p.change7d_pct != null && <span>7 days <Change value={p.change7d_pct} /></span>}
              {p.change30d_pct != null && <span>30 days <Change value={p.change30d_pct} /></span>}
              <span>{p.sale_count.toLocaleString()} sales{p.low_data ? ', low data' : ''}</span>
            </p>
          )}
          {p.price_source && <p className="text-xs text-chalk-soft mt-2">Price from {p.price_source === 'tcgplayer' ? 'TCGplayer' : p.price_source === 'ebay' ? 'eBay sales' : 'TCGCSV (TCGplayer)'}.</p>}
        </div>
      </div>

      <section className="glass rounded-panel p-5 mt-8" aria-labelledby="sealed-chart">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <h2 id="sealed-chart" className="font-display text-lg font-semibold">Price history</h2>
          <div className="flex gap-1" role="group" aria-label="Chart range">
            {RANGES.map(r => <button key={r.key} type="button" aria-pressed={range === r.key} className={chip(range === r.key)} onClick={() => setRange(r.key)}>{r.label}</button>)}
          </div>
        </div>
        {points.length < 2
          ? <p className="text-sm text-chalk-soft py-10 text-center">Not enough history yet. We save one price a day, so the chart fills in over time.</p>
          : <PriceChart points={points} />}
      </section>

      <section className="glass rounded-panel p-5 mt-6" aria-labelledby="sealed-add">
        <h2 id="sealed-add" className="font-display text-lg font-semibold mb-4">Add to my collection</h2>
        <AddForm product={p} user={user} />
      </section>
    </>
  )
}

export default SealedProduct
