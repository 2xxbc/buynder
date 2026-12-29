// The arithmetic behind "Is it worth grading?". Plain functions, no page code, so a test can check every number.
// Honest rules: a missing price stays missing (never estimated); a graded price with no sale in the last 30 days is NOT used (price_rules.graded_summary sends
// price = null for it); "Low data" prices are used but stay labelled; nothing is worked out until the person has entered the grading fee.

export const GRADES = [10, 9, 8]
export const COMPANY = 'PSA'
export const CONDITION_KEY = { NM: 'NEAR_MINT', LP: 'LIGHTLY_PLAYED', MP: 'MODERATELY_PLAYED', HP: 'HEAVILY_PLAYED', DMG: 'DAMAGED' }

// "12", "12.5", "12,50", "$12" -> 12.5; anything else (empty, text, negative, absurd) -> null
export function money(text, max = 100000) {
  if (text === null || text === undefined) return null
  const t = String(text).trim().replace(/^\$/, '').replace(',', '.')
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null
  const n = Number(t)
  return n <= max ? n : null
}

// the selling fee percent: 0 to 99 (a fee of 100 % or more makes no sense and would divide by zero)
export function percent(text) {
  if (text === null || text === undefined || String(text).trim() === '') return 0
  const t = String(text).trim().replace('%', '').replace(',', '.')
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null
  const n = Number(t)
  return n <= 99 ? n : null
}

export function cardsSent(text) {
  const t = String(text ?? '').trim()
  if (t === '') return 1
  if (!/^\d+$/.test(t)) return null
  const n = Number(t)
  return n >= 1 && n <= 500 ? n : null
}

// the graded price entry for one PSA grade from /card-prices -> { grade, price, status, ... } (price null when there is none to use)
export function gradedFor(graded, grade) {
  const g = (graded || []).find(x => x.company === COMPANY && Number(x.grade) === grade)
  if (!g) return { grade, found: false, price: null, status: 'missing' }
  return { grade, found: true, price: g.price, status: g.status, lastSold: g.last_sold, lastPrice: g.last_price, salesEver: g.sales_ever, approx: g.approx, source: g.source }
}

// costs: { fee, postage, cards, insurance, sellPct } (numbers; fee null = not entered)
// -> { perCard (the grading costs for one card), breakEven (null when no raw price or no fee), rows: [{ grade, in range, price, status, net, gain }] }
export function figures({ raw, graded, range, costs }) {
  const sell = (costs.sellPct || 0) / 100
  const fee = costs.fee
  const perCard = fee === null || fee === undefined ? null : fee + (costs.postage || 0) / (costs.cards || 1) + (costs.insurance || 0)
  const rawNet = raw === null || raw === undefined ? null : raw * (1 - sell)
  const breakEven = perCard === null || raw === null || raw === undefined ? null : raw + perCard / (1 - sell)
  const rows = GRADES.map(grade => {
    const g = gradedFor(graded, grade)
    const inRange = !!range && grade >= range[0] && grade <= range[1]
    const net = g.price === null || perCard === null ? null : g.price * (1 - sell) - perCard
    const gain = net === null || rawNet === null ? null : net - rawNet
    return { ...g, inRange, net, gain }
  })
  return { perCard, rawNet, breakEven, rows }
}

export function usd(n) {
  if (n === null || n === undefined || !Number.isFinite(n)) return null
  const sign = n < 0 ? '-' : ''
  return `${sign}$${Math.abs(n).toFixed(2)}`
}
