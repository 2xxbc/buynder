// Pure helpers for the Collection page: filter, sort, totals of what's shown, and the CSV export.
import { conditionLabel, pickOf, splitPick } from './ui'
import { isoDate } from './niceDate'
import { momentDay } from './moment'

const dayKey = raw => momentDay(raw) || isoDate(raw)        // date_added is a moment: the visitor's own day (a plain date stays as written)

export const SORTS = [
  { value: 'newest', label: 'Newest first' },
  { value: 'value', label: 'Value, high to low' },
  { value: 'pnl_high', label: 'P&L, best first' },
  { value: 'pnl_low', label: 'P&L, worst first' },
  { value: 'name', label: 'Name, A to Z' },
  { value: 'set', label: 'Set, A to Z' },
]

const cond = item => item.card_condition || 'NEAR_MINT'
// The condition filter: 'Lightly played' shows every Lightly played card (plain, plus and minus); plus or minus shows only that pick
const matchesCondition = (item, wanted) => splitPick(wanted).sign ? pickOf(item) === wanted : cond(item) === wanted

// Numbers sort high to low with "no value" always last, so unknowns never crowd the top
const byNumber = (get, dir) => (a, b) => {
  const x = get(a), y = get(b)
  if (x == null && y == null) return 0
  if (x == null) return 1
  if (y == null) return -1
  return dir * (x - y)
}

export function filterAndSort(items, { query = '', set = '', condition = '', sort = 'newest' }) {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const out = items.filter(i => {
    if (set && i.set_name !== set) return false
    if (condition && !matchesCondition(i, condition)) return false
    const hay = `${i.name} ${i.set_name}`.toLowerCase()
    return words.every(w => hay.includes(w))
  })
  const sorters = {
    newest: (a, b) => dayKey(b.date_added).localeCompare(dayKey(a.date_added)),     // (the server sends "Sun, 27 Dec 2026 ...": text order would be weekday order)
    value: byNumber(i => i.total_value == null || i.current_price == null ? null : i.total_value, -1),
    pnl_high: byNumber(i => i.profit_loss, -1),
    pnl_low: byNumber(i => i.profit_loss, 1),
    name: (a, b) => String(a.name).localeCompare(String(b.name)),
    set: (a, b) => String(a.set_name).localeCompare(String(b.set_name)) || String(a.name).localeCompare(String(b.name)),
  }
  return out.sort(sorters[sort] || sorters.newest)
}

// Value, paid and P&L of the cards in view, counted the same way the page's totals are:
// a card with no price is left out of value, a card with no price paid is left out of paid and P&L.
export function viewTotals(items) {
  let value = 0, paid = 0, pnl = 0, noPrice = 0
  for (const i of items) {
    const priced = i.current_price != null
    if (priced) value += Number(i.total_value ?? i.current_price * i.quantity)
    else noPrice += 1
    if (i.price_paid != null && priced) { paid += Number(i.total_paid ?? i.price_paid * i.quantity); pnl += Number(i.profit_loss ?? 0) }
  }
  return { value, paid, pnl, noPrice, count: items.length }
}

// A cell that starts with = + - @ would run as a formula when the file is opened in a spreadsheet
const cell = v => {
  let s = v == null ? '' : String(v)
  if (/^[=+\-@\t\r]/.test(s) && Number.isNaN(Number(s))) s = `'${s}`
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

export function toCsv(items) {
  const head = ['Name', 'Set', 'Condition', 'Quantity', 'Price paid (each)', 'Current price (each)', 'Price source', 'Value', 'P&L', 'Date added']
  const rows = items.map(i => [
    i.name, i.set_name, conditionLabel(cond(i), i.condition_sign), i.quantity, i.price_paid, i.current_price,
    i.current_price == null ? '' : (i.price_source || 'PokeTrace') + (i.price_condition && i.price_condition !== cond(i) ? ' (Near Mint price)' : ''),
    i.current_price == null ? '' : i.total_value, i.profit_loss, dayKey(i.date_added),
  ])
  return [head, ...rows].map(r => r.map(cell).join(',')).join('\r\n') + '\r\n'
}

// Save the CSV as a download. Returns false if the browser won't allow it.
export function downloadCsv(items, filename = 'buynder-collection.csv') {
  try {
    const url = URL.createObjectURL(new Blob(['﻿' + toCsv(items)], { type: 'text/csv;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    return true
  } catch {
    return false
  }
}
