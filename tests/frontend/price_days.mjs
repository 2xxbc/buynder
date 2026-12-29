import assert from 'node:assert/strict'
import { recordedMs, recordedDay, dayText, firstDayOfRange, inLastDays, onOrBeforeDaysAgo } from '../../frontend/src/components/priceDays.js'

// the nightly point: 03:00 UTC on Dec 28 shows as Dec 28 in every zone (it used to read Dec 27 west of UTC)
for (const tz of ['America/New_York', 'America/Los_Angeles', 'UTC', 'Europe/Berlin', 'Asia/Tokyo', 'Pacific/Auckland']) {
  process.env.TZ = tz
  assert.equal(dayText('Mon, 28 Dec 2026 03:00:00 GMT', { year: 'numeric', month: 'short', day: 'numeric' }), 'Dec 28, 2026', tz)
  assert.equal(dayText('2026-12-28T03:00:00', { month: 'short', day: 'numeric' }), 'Dec 28', `${tz}: no zone in the text means UTC`)
  assert.equal(recordedMs('2026-12-28 03:00:00'), Date.UTC(2026, 11, 28, 3), tz)
}
// the edges: "last 7 days" from Dec 28 starts on Dec 21 (UTC), whatever time of day it is now or in which zone the visitor is
const day = (y, m, d, h = 12) => Date.UTC(y, m - 1, d, h)
for (const tz of ['America/Los_Angeles', 'Asia/Tokyo']) {
  process.env.TZ = tz
  for (const hour of [0, 3, 12, 23]) {
    const now = day(2026, 12, 28, hour)
    for (const days of [7, 30, 90]) {
      const first = firstDayOfRange(now, days)
      const iso = d => new Date((first + d) * 86400000).toISOString().slice(0, 10)
      assert.equal(iso(0), new Date(Date.UTC(2026, 11, 28 - days)).toISOString().slice(0, 10), `${days} days from Dec 28`)
      assert.ok(inLastDays(`${iso(0)}T03:00:00`, now, days), `${days}d: the first day is in`)
      assert.ok(!inLastDays(`${iso(-1)}T23:59:59`, now, days), `${days}d: the day before is out`)
      // the baseline for the % change is the SAME boundary: on or before the first day
      assert.ok(onOrBeforeDaysAgo(`${iso(0)}T23:00:00`, now, days) && !onOrBeforeDaysAgo(`${iso(1)}T00:00:00`, now, days), `${days}d: the change baseline uses the same day`)
      assert.ok(inLastDays(`${iso(days)}T00:00:00`, now, days), `${days}d: today is in`)
    }
  }
}
console.log('price_days: all passed')
