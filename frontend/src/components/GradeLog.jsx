import { useEffect, useId, useState } from 'react'
import { apiFetch } from '../config'
import { btn, field } from './ui'
import { niceDate, localToday } from './niceDate'

// "My grade checks": the person CHOOSES to save a grade check as numbers only (our grade, range, the four sub-scores, the card's name, the day), and later enters the
// real grade that came back and the company. Never a photo. Each person sees only their own. Hidden when the server says the table is not there yet (migration 016).
//   <SaveCheck result={r} />   on the result page    <SavedChecks />   on the first Grade check screen

const COMPANIES = ['PSA', 'BGS', 'CGC', 'TAG', 'ACE', 'SGC', 'OTHER']
const GRADES = Array.from({ length: 19 }, (_, i) => 1 + i * 0.5).reverse()     // 10, 9.5 ... 1

// only the numbers leave the page: never a picture, a text or anything else from the result
function numbersOnly(r) {
  const subscores = {}
  for (const k of ['centering', 'corners', 'edges', 'surface']) subscores[k] = { score: r.subscores?.[k]?.score ?? null }
  return { grade: r.grade, range: r.range, confidence: r.confidence, subscores }
}

async function call(path, method, body) {
  let res
  try {
    res = await apiFetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : undefined, body: body ? JSON.stringify(body) : undefined })
  } catch {
    throw new Error('Could not reach the server. Check your connection and try again.')
  }
  const data = await res.json().catch(() => null)
  if (!res.ok || !data || data.error) throw new Error(data?.error || `Something went wrong (error ${res.status}). Please try again.`)
  return data
}

function useLog() {
  const [state, setState] = useState({ loaded: false, available: false, entries: [], summary: {}, min: 10 })
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let off = false
    call('/grade-log', 'GET')
      .then(d => { if (!off) setState({ loaded: true, available: !!d.available, entries: d.entries || [], summary: d.summary || {}, min: d.min_for_summary || 10 }) })
      .catch(() => { if (!off) setState(s => ({ ...s, loaded: true, available: false })) })
    return () => { off = true }
  }, [tick])
  return [state, () => setTick(t => t + 1)]
}

export function SaveCheck({ result }) {
  const uid = useId()
  const [log] = useLog()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [setName_, setSet] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [saved, setSaved] = useState(null)      // the numbers that were saved (so a later change on the page is never mistaken for them)
  if (!log.available) return null
  const now = numbersOnly(result)
  const changed = saved !== null && JSON.stringify(saved) !== JSON.stringify(now)

  async function save() {
    setBusy(true); setErr('')
    try {
      await call('/grade-log', 'POST', { card_name: name, set_name: setName_, local_day: localToday(), result: now })
      setSaved(now); setOpen(false)
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }

  return (
    <section className="glass rounded-panel p-5 sm:p-6 mb-6" aria-labelledby={`${uid}-h`} data-testid="save-check">
      <h2 id={`${uid}-h`} className="font-semibold text-lg">Save this check (optional)</h2>
      <p className="text-sm text-chalk-soft mt-1 mb-4 max-w-2xl">
        Keep our grade for this card as numbers only, then add the real grade when it comes back and see how close we were. No photo is saved, only you can see it,
        and you can change or delete it any time.
      </p>
      {saved && (
        <div role="status" data-testid="save-done" className="mb-3">
          <p className="text-sm text-up-bright">Saved: {saved.grade}, likely {saved.range[0]} to {saved.range[1]}. Find it under “My saved grade checks” when you check another card.</p>
          {changed && (
            <p className="text-sm mt-2" data-testid="save-changed">
              The grade on this page is now <strong>{now.grade}, likely {now.range[0]} to {now.range[1]}</strong>, but what was saved is the earlier {saved.grade}. Save the new numbers as another entry if you want them kept.
            </p>
          )}
        </div>
      )}
      {(!saved || changed) && !open && (
        <button type="button" className={btn.secondary} onClick={() => setOpen(true)} data-testid="save-open">{changed ? 'Save the new numbers as another entry' : 'Save this check'}</button>
      )}
      {open && (
        <div className="grid sm:grid-cols-2 gap-4 max-w-2xl">
          <div>
            <label htmlFor={`${uid}-n`} className="block text-sm mb-1">Card name</label>
            <input id={`${uid}-n`} className={field} value={name} maxLength={120} onChange={e => setName(e.target.value)} autoComplete="off" data-testid="save-name" />
          </div>
          <div>
            <label htmlFor={`${uid}-s`} className="block text-sm mb-1">Set (optional)</label>
            <input id={`${uid}-s`} className={field} value={setName_} maxLength={120} onChange={e => setSet(e.target.value)} autoComplete="off" />
          </div>
          <div className="sm:col-span-2 flex flex-wrap gap-3">
            <button type="button" className={btn.primary} disabled={busy || !name.trim()} onClick={save} data-testid="save-go">{busy ? 'Saving…' : 'Save'}</button>
            <button type="button" className={btn.secondary} disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </div>
      )}
      <div aria-live="polite">{err && <p className="text-sm text-down-bright mt-3" role="alert" data-testid="save-err">{err}</p>}</div>
    </section>
  )
}

function Entry({ e, onChange, onDelete }) {
  const uid = useId()
  const [company, setCompany] = useState(e.real_company || 'PSA')
  const [grade, setGrade] = useState(e.real_grade !== null ? String(e.real_grade) : '')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [confirm, setConfirm] = useState(false)

  async function putReal(c, g) {
    setBusy(true); setErr('')
    try { await call(`/grade-log/${e.id}`, 'PUT', { real_company: c, real_grade: g }); await onChange() } catch (x) { setErr(x.message) } finally { setBusy(false) }
  }
  async function remove() {
    setBusy(true); setErr('')
    try { await call(`/grade-log/${e.id}`, 'DELETE'); await onDelete() } catch (x) { setErr(x.message); setBusy(false) }
  }
  const diff = e.real_grade !== null ? e.real_grade - e.our_grade : null

  return (
    <li className="rounded-chip bg-chalk/[0.06] p-4" data-testid="log-entry">
      <p className="font-semibold">{e.card_name}</p>
      {e.set_name && <p className="text-sm text-chalk-soft">{e.set_name}</p>}
      <p className="text-sm text-chalk-soft">{niceDate(e.checked_on) || e.checked_on}</p>
      <dl className="mt-2 grid grid-cols-2 gap-3 text-sm">
        <div><dt className="text-chalk-soft">Our grade</dt><dd className="tabular-nums font-semibold">{e.our_grade}</dd><dd className="text-xs text-chalk-soft">likely {e.range[0]} to {e.range[1]}</dd></div>
        <div><dt className="text-chalk-soft">Real grade</dt>
          <dd className="tabular-nums font-semibold" data-testid="log-real">{e.real_grade !== null ? `${e.real_company} ${e.real_grade}` : <span className="font-normal text-chalk-soft">Not entered yet</span>}</dd>
          {diff !== null && <dd className="text-xs text-chalk-soft">{diff === 0 ? 'same as ours' : `${Math.abs(diff)} ${diff > 0 ? 'above' : 'below'} ours`}</dd>}</div>
      </dl>
      <dl className="mt-2 grid grid-cols-4 gap-2 text-xs">
        {[['centering', 'Centering'], ['corners', 'Corners'], ['edges', 'Edges'], ['surface', 'Surface']].map(([k, label]) => (
          <div key={k}><dt className="text-chalk-soft">{label}</dt><dd className="tabular-nums">{e.subscores[k] ?? 'Not checked'}</dd></div>
        ))}
      </dl>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor={`${uid}-c`} className="block text-xs text-chalk-soft mb-1">Company</label>
          <select id={`${uid}-c`} className={`${field} min-h-[44px]`} value={company} onChange={ev => setCompany(ev.target.value)} disabled={busy}>
            {COMPANIES.map(c => <option key={c} value={c}>{c === 'OTHER' ? 'Other' : c}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${uid}-g`} className="block text-xs text-chalk-soft mb-1">Grade that came back</label>
          <select id={`${uid}-g`} className={`${field} min-h-[44px]`} value={grade} onChange={ev => setGrade(ev.target.value)} disabled={busy} data-testid="log-grade">
            <option value="">Choose</option>
            {GRADES.map(g => <option key={g} value={g}>{g}</option>)}
          </select>
        </div>
        <button type="button" className={btn.secondary} disabled={busy || !grade} onClick={() => putReal(company, Number(grade))} data-testid="log-save-real">Save real grade</button>
        {e.real_grade !== null && <button type="button" className={btn.danger} disabled={busy} onClick={() => { setGrade(''); putReal(null, null) }}>Clear it</button>}
        {!confirm
          ? <button type="button" className={btn.danger} disabled={busy} onClick={() => setConfirm(true)}>Delete</button>
          : <span className="inline-flex items-center gap-2 text-sm">Delete this entry?
            <button type="button" className={btn.danger} onClick={remove} disabled={busy} data-testid="log-delete-yes">Yes, delete</button>
            <button type="button" className="underline underline-offset-4 py-2" onClick={() => setConfirm(false)}>Keep</button></span>}
      </div>
      <div aria-live="polite">{err && <p className="text-sm text-down-bright mt-2" role="alert">{err}</p>}</div>
    </li>
  )
}

export function SavedChecks() {
  const uid = useId()
  const [log, reload] = useLog()
  const [open, setOpen] = useState(false)
  if (!log.available || log.entries.length === 0) return null
  const companies = Object.keys(log.summary)

  return (
    <section className="glass rounded-panel p-5 sm:p-6 mb-8" aria-labelledby={`${uid}-h`} data-testid="saved-checks">
      <h2 id={`${uid}-h`} className="font-semibold text-lg">My saved grade checks ({log.entries.length})</h2>
      <p className="text-sm text-chalk-soft mt-1 mb-3 max-w-2xl">Numbers only, no photos, only you can see them. Add the real grade when it comes back.</p>
      <button type="button" className={btn.secondary} aria-expanded={open} onClick={() => setOpen(v => !v)} data-testid="log-toggle">{open ? 'Hide' : 'Show'}</button>
      {open && (
        <div className="mt-5">
          <div data-testid="log-summary" className="mb-5">
            {companies.length === 0
              ? <p className="text-sm text-chalk-soft">No real grades entered yet. Once you add some, you will see how close we were.</p>
              : companies.map(c => {
                const s = log.summary[c]
                return (
                  <p key={c} className="text-sm mb-1" data-testid={`log-summary-${c}`}>
                    <strong>{c === 'OTHER' ? 'Other companies' : c}:</strong> {s.cards} card{s.cards === 1 ? '' : 's'}, {s.exact} exactly the same, {s.within_one} within 1.
                    {s.too_few && <span className="text-chalk-soft"> That is too few cards (under {log.min}) to judge how good our grades are.</span>}
                  </p>
                )
              })}
            {companies.length > 1 && <p className="text-xs text-chalk-soft mt-1">Each company is counted on its own; they use different scales, so they are never added together.</p>}
          </div>
          <ul className="space-y-3">
            {log.entries.map(e => <Entry key={e.id} e={e} onChange={reload} onDelete={reload} />)}
          </ul>
        </div>
      )}
    </section>
  )
}
