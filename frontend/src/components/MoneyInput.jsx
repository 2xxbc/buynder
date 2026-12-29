import { useId } from 'react'
import { field } from './ui'
import { readMoney, moneyPreview } from './salePrice'

// A money box that reads what was typed by the ONE money rule (components/salePrice.js), like the server does.
// Why not <input type="number">: Chromium silently drops a typed comma there, so "12,5" turns into 125 (ten times too much).
// Here the text stays exactly as typed (onChange gets the normal event), the phone shows the decimal keyboard, and a line under
// the box says what will be saved ("$12.50") or what is wrong, before anything is sent.
//   note={false} leaves the line out (for a small box in a tight row: a wrong amount still turns the box red and is refused on send).
//   unit="percent" reads the same way but shows "12.5%"; blank is allowed (the caller decides if a blank is OK).
export default function MoneyInput({ value, onChange, unit = 'dollars', word, className = field, id, disabled, placeholder, describedBy, note = true, ...rest }) {
  const auto = useId()
  const inputId = id || auto
  const noteId = `${inputId}-money`
  const text = String(value ?? '')
  const blank = text.trim() === ''
  const r = blank ? null : readMoney(text, { word: word || (unit === 'percent' ? 'percent' : 'amount') })
  const bad = r && r.error
  const shown = r && r.value !== undefined ? (unit === 'percent' ? `${r.value}%` : moneyPreview(r.value)) : null
  return (
    <>
      <input {...rest} id={inputId} type="text" inputMode="decimal" autoComplete="off" value={text} onChange={onChange} disabled={disabled}
        placeholder={placeholder} className={className} aria-invalid={bad ? true : undefined}
        aria-describedby={[describedBy, blank || !note ? null : noteId].filter(Boolean).join(' ') || undefined}
        title={bad && !note ? r.error : undefined} />
      {note && !blank && !disabled && (
        <p id={noteId} data-testid="money-note" className={`text-xs mt-1 ${bad ? 'text-down-bright font-semibold' : 'text-chalk-soft'}`}>
          {bad ? r.error : `Will be saved as ${shown}`}
        </p>
      )}
    </>
  )
}
