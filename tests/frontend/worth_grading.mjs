// node tests/frontend/worth_grading.mjs : the "worth grading" arithmetic and its honesty rules
import assert from 'node:assert/strict'
import { money, percent, cardsSent, gradedFor, figures, usd } from '../../frontend/src/components/worthGrading.js'

let n = 0
const t = (name, fn) => { fn(); n++; console.log('PASS', name) }
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`)

const graded = [
  { company: 'PSA', grade: '10', price: 150, status: 'ok', last_sold: '2026-12-20', last_price: 150, sales_ever: 255, source: 'eBay' },
  { company: 'PSA', grade: '9', price: 40, status: 'low', last_sold: '2026-12-10', last_price: 40, sales_ever: 6, source: 'eBay' },
  { company: 'PSA', grade: '8', price: null, status: 'none', last_sold: '2025-01-02', last_price: 22, sales_ever: 30, source: 'eBay' },
  { company: 'CGC', grade: '10', price: 999, status: 'ok' },
]

t('money', () => {
  assert.equal(money('12'), 12); assert.equal(money('$12.5'), 12.5); assert.equal(money('12,50'), 12.5)
  for (const bad of ['', ' ', 'abc', '-3', '1.234', '1e3', '99999999', null, undefined, '1 2']) assert.equal(money(bad), null, String(bad))
  assert.equal(money('0'), 0)
})
t('percent: empty is 0, 100 and over are refused', () => {
  assert.equal(percent(''), 0); assert.equal(percent('13.25%'), 13.25); assert.equal(percent('99'), 99)
  for (const bad of ['100', '250', '-1', 'x']) assert.equal(percent(bad), null, bad)
})
t('cards sent', () => {
  assert.equal(cardsSent(''), 1); assert.equal(cardsSent('5'), 5)
  for (const bad of ['0', '-2', '1.5', 'x', '501']) assert.equal(cardsSent(bad), null, bad)
})
t('only PSA entries are used, a missing grade is missing', () => {
  assert.equal(gradedFor(graded, 10).price, 150)
  assert.equal(gradedFor(graded, 9).status, 'low')
  assert.equal(gradedFor(graded, 8).price, null)         // no sale in 30 days: never the old price
  assert.equal(gradedFor([], 10).found, false); assert.equal(gradedFor(undefined, 10).status, 'missing')
})
t('no fee entered: no net, no gain, no break-even', () => {
  const f = figures({ raw: 10, graded, range: [8, 9], costs: { fee: null, postage: 0, cards: 1, insurance: 0, sellPct: 0 } })
  assert.equal(f.perCard, null); assert.equal(f.breakEven, null)
  for (const r of f.rows) { assert.equal(r.net, null); assert.equal(r.gain, null) }
})
t('plain numbers, fee only', () => {
  const f = figures({ raw: 10, graded, range: [8, 9], costs: { fee: 25, postage: 0, cards: 1, insurance: 0, sellPct: 0 } })
  near(f.breakEven, 35)
  const [g10, g9, g8] = f.rows
  near(g10.net, 125); near(g10.gain, 115)
  near(g9.net, 15); near(g9.gain, 5)
  assert.equal(g8.net, null); assert.equal(g8.gain, null)       // no recent sale: not worked out, never estimated
  assert.deepEqual(f.rows.map(r => r.inRange), [false, true, true])
})
t('postage is split over the cards, insurance is per card, selling fee comes off both sides', () => {
  const f = figures({ raw: 20, graded, range: [10, 10], costs: { fee: 20, postage: 30, cards: 3, insurance: 2, sellPct: 10 } })
  near(f.perCard, 20 + 10 + 2)
  near(f.rawNet, 18)
  near(f.breakEven, 20 + 32 / 0.9)
  const g10 = f.rows[0]
  near(g10.net, 150 * 0.9 - 32); near(g10.gain, 150 * 0.9 - 32 - 18)
  // at the break-even sale price graded and raw come out the same
  const p = f.breakEven
  near(p * 0.9 - 32, 18)
})
t('no raw price: graded net is shown, no gain, no break-even', () => {
  const f = figures({ raw: null, graded, range: [9, 10], costs: { fee: 25, postage: 0, cards: 1, insurance: 0, sellPct: 0 } })
  assert.equal(f.breakEven, null); assert.equal(f.rows[0].gain, null); near(f.rows[0].net, 125)
})
t('a loss is a negative number, not hidden', () => {
  const f = figures({ raw: 100, graded, range: [9, 9], costs: { fee: 60, postage: 0, cards: 1, insurance: 0, sellPct: 0 } })
  near(f.rows[1].gain, 40 - 60 - 100)
  assert.equal(usd(f.rows[1].gain), '-$120.00')
})
t('usd', () => { assert.equal(usd(5), '$5.00'); assert.equal(usd(null), null); assert.equal(usd(NaN), null) })
console.log(`\nAll ${n} passed`)
