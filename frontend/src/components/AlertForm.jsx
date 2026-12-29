import { useId } from 'react'
import MoneyInput from './MoneyInput'
import { Link } from 'react-router-dom'
import { field, label } from './ui'
import { ALERT_RULES } from './alertRules'

// Rule, number, and (for % rules) an optional minimum $ move
export default function AlertForm({ form, setForm, error }) {
  const id = useId()
  const rule = ALERT_RULES.find(r => r.value === form.rule) || ALERT_RULES[0]
  const pct = rule.unit === '%'
  return (
    <div className="space-y-4">
      <div>
        <label htmlFor={`${id}-rule`} className={label}>Alert me when the price</label>
        <select id={`${id}-rule`} value={form.rule} onChange={e => setForm({ ...form, rule: e.target.value })} className={field}>
          {ALERT_RULES.map(r => <option key={r.value} value={r.value}>{r.label}</option>)}
        </select>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div className={pct ? '' : 'col-span-2'}>
          <label htmlFor={`${id}-value`} className={label}>{pct ? 'Percent' : 'Price ($)'}</label>
          <MoneyInput id={`${id}-value`} unit={pct ? 'percent' : 'dollars'} placeholder={rule.placeholder} word={pct ? 'percent' : 'price'}
            value={form.value} onChange={e => setForm({ ...form, value: e.target.value })} />
        </div>
        {pct && (
          <div>
            <label htmlFor={`${id}-min`} className={label}>At least ($)</label>
            <MoneyInput id={`${id}-min`} placeholder="Optional" word="minimum change"
              value={form.min_change} onChange={e => setForm({ ...form, min_change: e.target.value })} />
          </div>
        )}
      </div>
      <p className="text-sm text-chalk-soft">
        Checked once a day, only with prices backed by a real sale in the last 30 days. Everything that triggers
        comes in one daily message, by email, Discord or both: choose on the <Link to="/alerts" className="underline underline-offset-4 hover:text-chalk">Alerts</Link> page.
      </p>
      {error && <p role="alert" className="text-sm font-semibold text-down-bright">{error}</p>}
    </div>
  )
}
