import { money } from './ui'

// What a collection card is worth now, as the API values it: its own condition's price, or Near Mint's
// when its condition has no recent sale (marked), or TCGplayer Market (one price per printing, marked "market (NM)"
// for other conditions), or no price at all when nothing sold in 30 days.
function priceNote(item) {
  const own = item.card_condition || 'NEAR_MINT'
  if (item.current_price == null) return item.price_status === 'unchecked' ? 'Not checked yet' : 'No recent sales'
  const notes = []
  if (item.price_source === 'TCGplayer Market') notes.push(own === 'NEAR_MINT' ? 'TCGplayer market' : 'TCGplayer market (NM)')
  else if (item.price_condition && item.price_condition !== own) notes.push('Near mint price')
  if (item.price_status === 'low') notes.push('low data')
  const text = notes.join(', ')
  return text ? text[0].toUpperCase() + text.slice(1) : null
}

// A hand-picked plus/minus: how its price was made, in plain words (or why another price is shown). It is long, so on a phone it must not sit in
// the narrow Now column: PriceNow({ noSignNote }) leaves it out and the page puts <SignNote> on its own full-width line instead.
export function SignNote({ item, className = '' }) {
  if (!item.price_note) return null
  return <p data-testid="sign-note" className={`text-xs text-chalk-soft font-normal ${className}`}>{item.price_note}</p>
}

export default function PriceNow({ item, noSignNote = false }) {
  const note = priceNote(item)
  return (
    <>
      {item.current_price == null ? <span className="text-chalk-soft">—</span> : money(item.current_price)}
      {note && <span className="block text-xs text-chalk-soft font-normal">{note}</span>}
      {!noSignNote && item.price_note && <span data-testid="sign-note" className="block text-xs text-chalk-soft font-normal max-w-[16rem] ml-auto">{item.price_note}</span>}
    </>
  )
}
