import { useEffect, useState } from 'react'
import { momentDateTime } from '../components/moment'
import { Link } from 'react-router-dom'
import { API_URL, apiFetch } from '../config'

// Owner-only "Recent scans": what the scanner read and picked, what the person then chose, and a misses view that
// shows where it got it wrong (useful for training). Photos exist only for the owner's own scans.
function cardLine(c) {
  return c ? `${c.name || 'Unknown card'}${c.set ? ` · ${c.set}` : ''}${c.number ? ` #${c.number}` : ''}` : 'Unknown card'
}

// The saved photo of a scan (owner only). A missing or unreadable file shows the plain "No photo" box instead of a broken icon.
function Thumb({ scan }) {
  const [broken, setBroken] = useState(false)
  const box = 'w-20 h-28 rounded-[10px] shrink-0'
  if (!scan.has_photo || broken) {
    return <div className={`${box} bg-chalk/[0.06] text-xs text-chalk-soft flex items-center justify-center text-center p-2`}>No photo</div>
  }
  return <img src={`${API_URL}/admin/scans/${scan.id}/photo`} alt={`Photo of scan ${scan.id}`} loading="lazy"
    onError={() => setBroken(true)} className={`${box} object-cover bg-chalk/10`} />
}

export default function ScanHistory() {
  const [misses, setMisses] = useState(false)
  const [data, setData] = useState(null)       // { scans, keep_days } | { denied: true } | { failed: true }

  useEffect(() => {
    let cancelled = false
    apiFetch(`/admin/scans?limit=100${misses ? '&misses=1' : ''}`)
      .then(async res => (res.ok ? res.json() : { denied: res.status === 404, failed: res.status !== 404 }))
      .then(d => { if (!cancelled) setData(d) })
      .catch(() => { if (!cancelled) setData({ failed: true }) })
    return () => { cancelled = true }
  }, [misses])

  if (data?.denied) {
    return (
      <div className="max-w-3xl mx-auto px-4 sm:px-6 py-16 text-center">
        <h1 className="font-display text-3xl font-semibold">Page not found</h1>
        <p className="text-chalk-soft mt-2">This page isn't available on your account. <Link to="/" className="underline underline-offset-2">Back to the market</Link>.</p>
      </div>
    )
  }

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 py-8 sm:py-12">
      <h1 className="font-display text-3xl sm:text-4xl font-semibold">Recent scans</h1>
      <p className="text-chalk-soft mt-2 mb-5">
        What the scanner picked, and what the person chose next. Results are kept for {data?.keep_days || 90} days. Photos are saved for the owner's own scans only.
      </p>
      <div className="flex gap-2 mb-6" role="group" aria-label="Which scans to show">
        {[[false, 'All scans'], [true, 'Misses']].map(([value, text]) => (
          <button key={text} type="button" onClick={() => { setData(null); setMisses(value) }} aria-pressed={misses === value}
            className={`px-4 py-2 rounded-full text-sm font-semibold border transition-colors ${misses === value ? 'bg-chalk text-stage border-chalk' : 'border-chalk/25 hover:bg-chalk/10'}`}>
            {text}
          </button>
        ))}
      </div>
      {misses && <p className="text-sm text-chalk-soft mb-4">A miss is a scan where the person picked a card other than our first choice, or where we were unsure and they picked nothing.</p>}

      {data === null && <p className="text-chalk-soft" role="status">Loading…</p>}
      {data?.failed && <p className="text-down-bright" role="alert">Couldn't load the scans. Reload the page, or try again in a minute.</p>}
      {data?.scans && data.scans.length === 0 && <p className="text-chalk-soft">{misses ? 'No misses yet.' : 'No scans yet.'}</p>}

      {data?.scans && data.scans.length > 0 && (
        <ul className="flex flex-col gap-3">
          {data.scans.map(s => (
            <li key={s.id} className="glass rounded-[20px] p-4 flex gap-4">
              <Thumb scan={s} />
              <div className="min-w-0 flex-1">
                <p className="text-sm text-chalk-soft">
                  {(momentDateTime(s.at) || '')} · {s.user} · {s.how === 'image' ? 'picture match' : s.how === 'slab' ? 'graded slab' : 'text'}{s.took_ms != null ? ` · ${(s.took_ms / 1000).toFixed(1)} s` : ''}
                </p>
                <p className="font-semibold mt-1 break-words">
                  Picked: {s.top[0] ? cardLine(s.top[0]) : 'nothing found'}
                  {s.top[0]?.score != null && <span className="text-chalk-soft font-normal"> ({s.top[0].score}%)</span>}
                  {s.best_match && <span className="text-up-bright text-xs font-semibold"> · Best match</span>}
                </p>
                {s.read_text && <p className="text-sm text-chalk-soft">Read: {s.read_text}</p>}
                {s.slab && <p className="text-sm text-chalk-soft">Slab: {[s.slab.company, s.slab.grade, s.slab.cert && `cert ${s.slab.cert}`].filter(Boolean).join(' ')}</p>}
                {s.top.length > 1 && <p className="text-xs text-chalk-soft mt-1 break-words">Also: {s.top.slice(1).map(cardLine).join(' | ')}</p>}
                <p className={`text-sm mt-2 ${s.miss ? 'text-down-bright' : 'text-chalk'}`}>
                  {s.picked
                    ? (s.picked_id === s.top[0]?.id ? `Person chose our first pick (${s.picked_action}).` : `Person chose something else (${s.picked_action}): ${cardLine(s.picked)}`)
                    : (s.confident ? 'Nothing added or watched yet.' : 'Not sure, and nothing chosen.')}
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
