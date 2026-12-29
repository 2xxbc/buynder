// Run: for z in America/New_York UTC Asia/Tokyo; do TZ=$z node tests/frontend/moment_zones.mjs; done - exits 1 on a failure
import assert from 'node:assert/strict'
import { asMoment, momentDate, momentDateTime, momentDay, dayOf, tradeDay, tradeDayKey } from '../../frontend/src/components/moment.js'
import { niceDate, isoDate, localToday } from '../../frontend/src/components/niceDate.js'

const zone = process.env.TZ
let n = 0
const eq = (a, b, m) => { n++; assert.equal(a, b, `[${zone}] ${m}`) }

// An offer sent at 11:45 PM Eastern on Dec 27 = 04:45 UTC on Dec 28. The server marks it Z.
const sent = '2026-12-28T04:45:00Z'
const expectDay = { 'America/New_York': 'Dec 27, 2026', 'UTC': 'Dec 28, 2026', 'Asia/Tokyo': 'Dec 28, 2026' }[zone]
eq(momentDate(sent), expectDay, 'the offer day in this zone')
eq(momentDay(sent), { 'America/New_York': '2026-12-27', 'UTC': '2026-12-28', 'Asia/Tokyo': '2026-12-28' }[zone], 'iso day in this zone')
eq(momentDateTime(sent), { 'America/New_York': 'Dec 27, 11:45 PM', 'UTC': 'Dec 28, 4:45 AM', 'Asia/Tokyo': 'Dec 28, 1:45 PM' }[zone], 'date and time in this zone')

// Old rows: no zone, or Flask's GMT text, mean the same moment
eq(momentDate('2026-12-28T04:45:00'), expectDay, 'old row without a zone is read as UTC')
eq(momentDate('Mon, 28 Dec 2026 04:45:00 GMT'), expectDay, 'Flask GMT text')
eq(momentDate('2026-12-28 04:45:00'), expectDay, 'MySQL-style text')
eq(momentDate('2026-12-28T13:45:00+09:00'), expectDay, 'an explicit offset')

// Near midnight in Tokyo: 23:30 UTC on the 27th is already the 28th in Tokyo, the 27th in New York
const late = '2026-12-27T23:30:00Z'
eq(momentDay(late), { 'America/New_York': '2026-12-27', 'UTC': '2026-12-27', 'Asia/Tokyo': '2026-12-28' }[zone], 'near midnight UTC')
eq(momentDay('2026-12-28T00:15:00Z'), { 'America/New_York': '2026-12-27', 'UTC': '2026-12-28', 'Asia/Tokyo': '2026-12-28' }[zone], 'just after midnight UTC')

// Plain calendar dates never shift, in any zone
eq(asMoment('2026-12-27'), null, 'a bare date is not a moment')
eq(niceDate('2026-12-27'), 'Dec 27, 2026', 'trade date')
eq(niceDate('2026-12-27T00:00:00'), 'Dec 27, 2026', 'release date with midnight')
eq(isoDate('Sun, 27 Dec 2026 00:00:00 GMT'), '2026-12-27', 'flask plain date')
eq(dayOf('2026-12-27'), 'Dec 27, 2026', 'dayOf keeps a plain date')
eq(dayOf(null), null, 'null')
eq(momentDate(null), null, 'null moment')
eq(momentDate('nonsense'), null, 'unreadable')

// The default date in a form is the visitor's own day (an instant 04:45 UTC on the 28th)
eq(localToday(new Date('2026-12-28T04:45:00Z')), { 'America/New_York': '2026-12-27', 'UTC': '2026-12-28', 'Asia/Tokyo': '2026-12-28' }[zone], 'form default day')
// Trade rows (the row's own created_at is the moment it was WRITTEN and is never used): an accepted offer carries its moment (each person's own day); a hand-logged or older trade keeps the typed date in every zone
const accepted = { id: 1, trade_date: '2026-12-28', accepted_at: '2026-12-28T04:45:00Z' }
eq(tradeDay(accepted), expectDay, 'accepted trade shows the visitor day')
eq(tradeDayKey(accepted), { 'America/New_York': '2026-12-27', 'UTC': '2026-12-28', 'Asia/Tokyo': '2026-12-28' }[zone], 'accepted trade sort day')
const typed = { id: 2, trade_date: '2026-03-15', accepted_at: null, created_at: '2026-12-28T04:45:00Z' }
eq(tradeDay(typed), 'Mar 15, 2026', 'a trade logged for March 15 still shows March 15 even though its row was written in December')
eq(tradeDayKey(typed), '2026-03-15', 'a hand-typed trade sorts on the typed date')
eq(tradeDay({ id: 3, trade_date: 'Sun, 27 Dec 2026 00:00:00 GMT' }), 'Dec 27, 2026', 'an old row without created_at')
console.log(`ok ${zone} (${n} checks)`)
