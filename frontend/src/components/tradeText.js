import { money, conditionLabel } from './ui'
import { dayOf } from './moment'

// "Near mint, paid $4.00, added Nov 2, 2026" - how one copy in the collection is told apart from another
export function copyText(c, { showPaid = true } = {}) {
  const bits = [conditionLabel(c.card_condition, c.condition_sign) || 'Condition not set']
  if (showPaid) bits.push(c.price_paid ? `paid ${money(c.price_paid)}` : 'price paid not set')
  if (c.quantity > 1) bits.push(`${c.quantity} owned`)
  const added = dayOf(c.date_added)                                        // null for a missing or unreadable date: then the line just leaves it out
  if (added) bits.push(`added ${added}`)
  return bits.join(', ')
}
