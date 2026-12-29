// Shared class strings + helpers so buttons, fields and panels match on every page.
// Binder (light) side unless the name says otherwise.

export const btn = {
  // Light pill — the main action on a page
  primary: 'inline-flex items-center justify-center gap-2 rounded-full bg-chalk text-stage font-semibold px-5 py-3 hover:bg-chalk/85 disabled:opacity-50 disabled:cursor-not-allowed transition-colors',
  // Outline pill — everything else
  secondary: 'inline-flex items-center justify-center gap-2 rounded-full border border-chalk/15 text-chalk font-semibold px-5 py-3 hover:bg-chalk/5 disabled:opacity-50 disabled:cursor-not-allowed transition-colors',
  // Small text button for destructive actions (remove, delete)
  danger: 'inline-block py-2 px-1 text-sm font-semibold text-down-bright hover:underline underline-offset-4',   // py-2: a 24px+ tap target
  // Lime button — showroom (dark) side only
  volt: 'inline-flex items-center justify-center gap-2 rounded-[4px] bg-volt text-stage font-bold px-5 py-3 hover:bg-volt-deep disabled:opacity-50 transition-colors',
}

export const fieldBase = 'bg-chalk/[0.06] border border-chalk/15 rounded-chip px-3.5 py-2.5 text-chalk placeholder:text-chalk-soft focus:border-chalk transition-colors'
export const field = `w-full ${fieldBase}`
export const label = 'block text-sm font-semibold text-chalk-soft mb-1.5'

// Small segmented chips (chart ranges, filters)
export const chip = active =>
  `px-3 py-1.5 rounded-full text-xs font-semibold transition-colors ${active ? 'bg-chalk text-stage' : 'text-chalk-soft hover:text-chalk hover:bg-chalk/5'}`

// $1,234.56 — or an em dash when there's no number
export const money = n => n == null || n === '' || Number.isNaN(Number(n))
  ? '—'
  : `$${Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

// +$12.00 / −$3.50 for profit & loss
export const signedMoney = n => n == null || Number.isNaN(Number(n))
  ? '—'
  : `${Number(n) >= 0 ? '+' : '−'}${money(Math.abs(Number(n)))}`
export const upDown = n => Number(n) >= 0 ? 'text-up-bright' : 'text-down-bright'

export const CONDITIONS = [
  { value: 'NEAR_MINT', label: 'Near mint' },
  { value: 'LIGHTLY_PLAYED', label: 'Lightly played' },
  { value: 'MODERATELY_PLAYED', label: 'Moderately played' },
  { value: 'HEAVILY_PLAYED', label: 'Heavily played' },
  { value: 'DAMAGED', label: 'Damaged' },
]
// Lightly played can also be picked as plus or minus by hand (needs the server's database change: /me says condition_signs).
// A pick is written 'LIGHTLY_PLAYED+' / 'LIGHTLY_PLAYED-' in the pickers; the server keeps card_condition = LIGHTLY_PLAYED and a separate sign.
// The words are "plus" and "minus" on purpose: a screen reader reads them right, which it does not do for "LP+" / "LP-".
export const SIGN_WORDS = { '+': 'plus', '-': 'minus' }
export const SIGN_NOTE = 'Plus and minus are your own pick, not an official grade.'
export const CONDITION_PICKS = CONDITIONS.flatMap(c => c.value === 'LIGHTLY_PLAYED'
  ? [c, { value: 'LIGHTLY_PLAYED+', label: 'Lightly played plus' }, { value: 'LIGHTLY_PLAYED-', label: 'Lightly played minus' }]
  : [c])
export const conditionOptions = signsOn => (signsOn ? CONDITION_PICKS : CONDITIONS)
export const splitPick = pick => {
  const sign = /[+-]$/.test(pick || '') ? pick.slice(-1) : null
  return { condition: sign ? pick.slice(0, -1) : pick, sign }
}
export const pickOf = item => {
  const c = item.card_condition || 'NEAR_MINT'
  return c === 'LIGHTLY_PLAYED' && item.condition_sign ? c + item.condition_sign : c
}
export const conditionLabel = (value, sign = null) => {
  if (sign && value === 'LIGHTLY_PLAYED') return `Lightly played ${SIGN_WORDS[sign] || ''}`.trim()
  if (/[+-]$/.test(value || '')) return conditionLabel(...Object.values(splitPick(value)))
  return CONDITIONS.find(c => c.value === value)?.label
    ?? (value ? value.replace(/_/g, ' ').toLowerCase().replace(/^\w/, c => c.toUpperCase()) : '')
}

// Read a design token (e.g. '--color-chalk') for places that can't use classes, like chart.js
export function token(name, alpha = 1) {
  const hex = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  if (alpha === 1 || !/^#[0-9a-f]{6}$/i.test(hex)) return hex
  const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16))
  return `rgb(${r} ${g} ${b} / ${alpha})`
}

// Where a card links to. Saved cards without a PokeTrace id use their watchlist id.
export const cardPath = card => card.poketrace_id ? `/card/${card.poketrace_id}` : `/card/saved/${card.id}`
