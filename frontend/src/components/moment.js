// ONE place that turns a MOMENT from the server into what the visitor sees, in the VISITOR'S OWN time zone.
//
// Two kinds of dates on this site, never mixed:
//   * a MOMENT (an offer sent, a share opened, a sync): the server stores UTC. Use the functions here.
//   * a plain CALENDAR DATE (trade date, a set's release date, a daily chart point, a date the person typed): not a moment, no zone, must NOT shift. Use niceDate.js.
// The server marks moments with "Z" ("2026-12-28T04:45:00Z"). Older text without a zone ("2026-12-28T04:45:00" or Flask's "Mon, 28 Dec 2026 04:45:00 GMT")
// is read as UTC too, so old rows show right. A bare "2026-12-28" is a calendar date, not a moment: asMoment gives null for it.

import { niceDate, isoDate } from './niceDate.js'

const ZONE = /(Z|GMT|UTC|[+-]\d\d:?\d\d)$/i

export function asMoment(raw) {
  if (raw == null || raw === '') return null
  if (raw instanceof Date) return Number.isNaN(raw.getTime()) ? null : raw
  const t = String(raw).trim()
  if (/^\d{4}-\d{1,2}-\d{1,2}$/.test(t)) return null                         // a calendar date, not a moment
  const d = new Date(ZONE.test(t) ? t : `${t.replace(' ', 'T')}Z`)
  return Number.isNaN(d.getTime()) ? null : d
}

const fmt = (raw, opts, zone) => {
  const d = asMoment(raw)
  return d ? d.toLocaleString(undefined, zone ? { ...opts, timeZone: zone } : opts) : null
}

// "Dec 27, 2026" in the visitor's zone (zone: only for tests)
export const momentDate = (raw, zone) => fmt(raw, { year: 'numeric', month: 'short', day: 'numeric' }, zone)
// "Dec 27, 11:45 PM"
export const momentDateTime = (raw, zone) => fmt(raw, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }, zone)
// "11:45:30 PM"
export const momentTime = (raw, zone) => fmt(raw, { hour: 'numeric', minute: '2-digit', second: '2-digit' }, zone)

// A day label for a value that may be either a moment (shown in the visitor's zone) or an already plain calendar date (shown as written).
export const dayOf = (raw, zone) => momentDate(raw, zone) ?? niceDate(raw)

// The day of a trade row, for whoever is looking. A trade made by accepting an offer carries its exact moment (accepted_at): the visitor's OWN day.
// A trade logged by hand, or any older one, has none: it keeps the date that was typed, never moved.
export const tradeDay = t => (asMoment(t.accepted_at) ? momentDate(t.accepted_at) : niceDate(t.trade_date))
export const tradeDayKey = t => (asMoment(t.accepted_at) ? momentDay(t.accepted_at) : isoDate(t.trade_date))

// The visitor's calendar day of a moment as "YYYY-MM-DD" (sorts as text; for a CSV). '' when it is not a moment.
export function momentDay(raw, zone) {
  const d = asMoment(raw)
  if (!d) return ''
  const p = new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit', ...(zone ? { timeZone: zone } : {}) }).formatToParts(d)
  const g = k => p.find(x => x.type === k).value
  return `${g('year')}-${g('month')}-${g('day')}`
}
