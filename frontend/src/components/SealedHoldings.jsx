import { useState } from 'react'
import MoneyInput from './MoneyInput'
import { Link } from 'react-router-dom'
import { apiFetch } from '../config'
import { money, signedMoney, upDown, field } from './ui'
import Stat from './Stat'
import SealedImage from './SealedImage'
import { kindLabel } from './sealedKinds'
import useSealedHoldings from './useSealedHoldings'

function Row({ item, onChanged }) {
  const [qty, setQty] = useState(String(item.quantity))
  const [paid, setPaid] = useState(item.price_paid == null ? '' : String(item.price_paid))
  const [error, setError] = useState('')

  async function save(body) {
    setError('')
    const res = await apiFetch(`/sealed/holdings/${item.id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    const d = await res.json().catch(() => ({}))
    if (!res.ok) { setError(d.error || "Couldn't save that."); return }
    onChanged()
  }
  async function remove() {
    if (!confirm(`Remove ${item.name} from your collection?`)) return
    await apiFetch(`/sealed/holdings/${item.id}`, { method: 'DELETE' })
    onChanged()
  }

  return (
    <li className="glass rounded-panel p-4 flex flex-col sm:flex-row sm:items-center gap-4">
      <Link to={`/sealed/${item.sealed_id}`} className="flex items-center gap-4 min-w-0 flex-1">
        <SealedImage src={item.image_url} alt="" className="w-16" />
        <span className="min-w-0">
          <span className="block font-semibold leading-snug">{item.name}</span>
          <span className="block text-xs text-chalk-soft truncate">{item.set_name}, {kindLabel(item.kind)}</span>
          <span className="block text-sm mt-1 tabular-nums">
            Now {item.current_price == null ? <span className="text-chalk-soft">no price yet</span> : money(item.current_price)}
            {item.profit_loss != null && <span className={`ml-2 font-semibold ${upDown(item.profit_loss)}`}>{signedMoney(item.profit_loss)}</span>}
          </span>
        </span>
      </Link>
      <div className="flex items-end gap-3">
        <label className="text-xs font-semibold text-chalk-soft">How many
          <input type="number" min="1" max="10000" step="1" inputMode="numeric" value={qty} onChange={e => setQty(e.target.value)}
            onBlur={() => Number(qty) !== item.quantity && save({ quantity: Number(qty) })} className={`${field} mt-1 w-20`} />
        </label>
        <label className="text-xs font-semibold text-chalk-soft">Paid each ($)
          <MoneyInput value={paid} placeholder="Unknown" word="price paid" onChange={e => setPaid(e.target.value)}
            onBlur={() => paid !== (item.price_paid == null ? '' : String(item.price_paid)) && save({ price_paid: paid.trim() === '' ? null : paid.trim() })} className={`${field} mt-1 w-28`} />
        </label>
        <button type="button" onClick={remove} className="inline-block py-2 px-1 text-sm font-semibold text-down-bright hover:underline underline-offset-4">Remove</button>
      </div>
      {error && <p role="alert" className="text-sm text-down-bright sm:basis-full">{error}</p>}
    </li>
  )
}

// "Sealed products" section of the Collection page. Hidden until the person owns at least one.
export default function SealedHoldings() {
  const { items, stats, reload } = useSealedHoldings()
  if (!stats || items.length === 0) return null
  return (
    <section className="mt-12" aria-labelledby="sealed-holdings-heading">
      <div className="flex items-baseline justify-between gap-4 mb-4">
        <h2 id="sealed-holdings-heading" className="font-display text-xl font-semibold">Sealed products</h2>
        <Link to="/sealed" className="text-sm font-semibold text-chalk-soft hover:text-chalk">Add more →</Link>
      </div>
      <div className="grid grid-cols-3 gap-3 sm:gap-4 mb-4">
        <Stat label="Sealed worth" value={money(stats.total_value)} note={stats.no_price_count > 0 ? `Leaves out ${stats.no_price_count} with no price` : undefined} />
        <Stat label="Paid" value={money(stats.total_paid)} />
        <Stat label="P&L" value={signedMoney(stats.unrealized_pnl)} valueClass={upDown(stats.unrealized_pnl)}
          note={stats.unpriced_count > 0 ? `Leaves out ${stats.unpriced_count} with no price paid` : undefined} />
      </div>
      <ul className="space-y-3">
        {items.map(i => <Row key={`${i.id}-${i.quantity}-${i.price_paid}`} item={i} onChanged={reload} />)}
      </ul>
    </section>
  )
}
