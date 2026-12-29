import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { parseSalePrice, readMoney, moneyPreview } from '../../frontend/src/components/salePrice.js'

const cases = JSON.parse(readFileSync(new URL('../fixtures/money_cases.json', import.meta.url))).cases
for (const [text, want] of cases) {
  const r = readMoney(text)
  if (want === null) assert.ok(r.error, `${JSON.stringify(text)} must be refused, got ${JSON.stringify(r)}`)
  else assert.deepEqual(r, { value: want }, text)
}
assert.match(parseSalePrice('').error, /Enter the price you sold it for/)
assert.match(parseSalePrice('abc').error, /sale price must be a number/)
assert.match(parseSalePrice('1000001').error, /between \$0 and \$1,000,000/)
assert.equal(moneyPreview(1250), '$1,250.00')
assert.equal(moneyPreview(12.5), '$12.50')
console.log(`sale_price: ${cases.length} cases on the page rule, all passed`)
