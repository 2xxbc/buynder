// Money typed by a person: the ONE rule, the same on the page and on the server (tests/fixtures/money_cases.json holds the cases for both).
//   - commas that split the number in proper groups of three (1,250  12,500  1,234,567, with or without a .75 part) are thousands separators
//   - ONE comma followed by one or two digits and no dot (12,5  12,50) is the decimal sign
//   - anything else with a comma (1,25,0  12,5000  ,5,) is refused: never guessed
// Blank is not zero. Limits 0 to 1,000,000. Returns { value } or { error }.
const GROUPED = /^\d{1,3}(,\d{3})+(\.\d+)?$/
const DECIMAL_COMMA = /^\d+,\d{1,2}$/
const PLAIN = /^(\d+(\.\d+)?|\.\d+)$/

export function readMoney(text, { blank = 'Enter an amount.', word = 'amount' } = {}) {
  const t = String(text ?? '').trim().replace(/[$\s]/g, '')
  if (t === '') return { error: blank }
  let clean
  if (!t.includes(',')) clean = t
  else if (GROUPED.test(t)) clean = t.replace(/,/g, '')
  else if (DECIMAL_COMMA.test(t)) clean = t.replace(',', '.')
  else return { error: `The ${word} must be a number, like 12.50.` }
  if (!PLAIN.test(clean)) return { error: `The ${word} must be a number, like 12.50.` }
  const value = Math.round(parseFloat(clean) * 100) / 100
  if (value < 0 || value > 1000000) return { error: `The ${word} must be between $0 and $1,000,000.` }
  return { value }
}

export function parseSalePrice(text) {
  return readMoney(text, { blank: 'Enter the price you sold it for (0 if you gave it away).', word: 'sale price' })
}

// "$1,250.00": what will be saved, shown under the field while typing
export function moneyPreview(value) {
  return value.toLocaleString('en-US', { style: 'currency', currency: 'USD' })
}
