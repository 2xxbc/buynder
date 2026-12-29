// Days on the price chart. Prices are recorded by the nightly sweep at about 3 AM UTC, so a point's day is its UTC day: in New York 3 AM UTC is 10 PM the evening
// BEFORE, and showing it in the visitor's own zone put the chart a day early for everyone in the Americas. Labels, the 7/30/90-day changes and the chart range
// buttons all use this one rule.
const DAY_MS = 86400000

// the instant of a recorded_at text; a text with no zone ("2026-12-27T03:00:00") is UTC, never the visitor's local time
export function recordedMs(raw) {
  const t = String(raw)
  return new Date(/(Z|GMT|UTC|[+-]\d\d:?\d\d)$/i.test(t.trim()) ? t : `${t.trim().replace(' ', 'T')}Z`).getTime()
}

// whole days since 1970-01-01, UTC
export const utcDay = ms => Math.floor(ms / DAY_MS)
export const recordedDay = raw => utcDay(recordedMs(raw))

// "Dec 27, 2026" for the point's UTC day
export function dayText(raw, opts = { year: 'numeric', month: 'numeric', day: 'numeric' }) {
  return new Date(recordedMs(raw)).toLocaleDateString(undefined, { timeZone: 'UTC', ...opts })
}

// the first UTC day inside "the last N days" (today counts): points on this day or later are in range
export const firstDayOfRange = (nowMs, days) => utcDay(nowMs) - days
// a point is in the last N days
export const inLastDays = (raw, nowMs, days) => recordedDay(raw) >= firstDayOfRange(nowMs, days)
// "closest price on or before N days ago": the same boundary day
export const onOrBeforeDaysAgo = (raw, nowMs, days) => recordedDay(raw) <= firstDayOfRange(nowMs, days)
