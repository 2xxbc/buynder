import { useId } from 'react'
import MoneyInput from './MoneyInput'
import { useAuth } from '../AuthContext'
import { SIGN_NOTE, conditionOptions, field, label } from './ui'

// Condition, quantity and price paid: the three things you say about a card you own.
// Used by "Add cards" on Collection and "Move to collection" on Watchlist.
export default function CollectionFields({ entry, setEntry, firstFieldRef }) {
  const id = useId()
  const { user } = useAuth()
  const signed = /[+-]$/.test(entry.condition || '')
  const set = key => e => setEntry({ ...entry, [key]: e.target.value })
  return (
    <div className="grid grid-cols-2 gap-3">
      <div className="col-span-2">
        <label htmlFor={`${id}-cond`} className={label}>Condition</label>
        <select id={`${id}-cond`} ref={firstFieldRef} value={entry.condition} onChange={set('condition')} className={field}>
          {conditionOptions(user?.condition_signs).map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
        </select>
        {signed && <p className="text-xs text-chalk-soft mt-1">{SIGN_NOTE}</p>}
      </div>
      <div>
        <label htmlFor={`${id}-qty`} className={label}>Quantity</label>
        <input id={`${id}-qty`} type="number" inputMode="numeric" min="1" max="999" step="1"
          value={entry.quantity} onChange={set('quantity')} className={field} />
      </div>
      <div>
        <label htmlFor={`${id}-paid`} className={label}>Price paid (each)</label>
        <MoneyInput id={`${id}-paid`} placeholder="Optional" word="price paid"
          value={entry.price_paid} onChange={set('price_paid')} />
      </div>
    </div>
  )
}
