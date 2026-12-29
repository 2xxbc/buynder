const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']

// Pulls [year, month, day] out of the date text the server sends: "2026-11-06", "2026-11-06T00:00:00", or Flask's "Sun, 27 Dec 2026 00:00:00 GMT".
// The day is read from the text itself (never converted between time zones), so it is the day the server wrote. null when it is not a date.
export function dateParts(raw) {
  if (raw == null) return null
  const t = String(raw).trim()
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})/.exec(t)
  if (m) return [Number(m[1]), Number(m[2]), Number(m[3])]
  m = /(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})/.exec(t)
  if (m) {
    const mo = MONTHS.indexOf(m[2].toLowerCase()) + 1
    if (mo) return [Number(m[3]), mo, Number(m[1])]
  }
  return null
}

// "2026-11-06" (sorts as text, good for a CSV) from any text dateParts understands; '' when it cannot be read.
export function isoDate(raw) {
  const p = dateParts(raw)
  if (!p) return ''
  return `${p[0]}-${String(p[1]).padStart(2, '0')}-${String(p[2]).padStart(2, '0')}`
}

// "Nov 6, 2026" from any text dateParts understands (built from the parts, so no time-zone shift); null when it cannot be read, never "null" text.
export function niceDate(raw) {
  const p = dateParts(raw)
  if (!p || !p[0] || !p[1] || !p[2]) return null
  const [y, m, d] = p
  const dt = new Date(y, m - 1, d)
  if (dt.getMonth() !== m - 1 || dt.getDate() !== d) return null
  return dt.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

// Today as "YYYY-MM-DD" in the PERSON'S time zone (toISOString() would give the UTC day: tomorrow, after 7 pm in US Eastern)
export function localToday(now = new Date()) {
  const p = n => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}`
}
