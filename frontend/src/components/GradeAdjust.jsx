import { useState } from 'react'
import { apiFetch } from '../config'
import { btn } from './ui'
import CenteringEditor from './CenteringEditor'
import CornerEditor from './CornerEditor'
import { startLines, toServer, sameLines } from './centeringLines'
import GradeSurface from './GradeSurface'

// "Check the lines": on the result page the person can move the centering lines and the card's four corners, and the grade is worked out again.
// Lines change CENTERING only. Nothing is stored: the numbers are sent to /grade-adjust and the page shows the new grade.
//   props: result ({ result, front, back } from /grade-check), setResult, photos ({ front: { file, url }, back }), levelIt

async function postJson(path, body) {
  let res
  try {
    res = await apiFetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  } catch {
    throw new Error('Could not reach the server. Check your connection and try again.')
  }
  let data = null
  try { data = await res.json() } catch { /* handled below */ }
  if (!res.ok || !data || data.error) throw new Error(data?.error || `Something went wrong (error ${res.status}). Please try again.`)
  return data
}

// "Updated: 8, likely 7 to 9." so the new grade is next to the message, not only far above it (a suspected-crease result shows a headline instead of one grade)
function nowGrade(r) {
  return r.crease ? 'Updated.' : `Updated: ${r.grade}, likely ${r.range[0]} to ${r.range[1]}.`
}

function initial(gate) {
  const lines = startLines(gate.editor)
  return { lines, original: lines, confirmed: !!gate.editor.measured, noBorder: false }
}

export default function GradeAdjust({ result, setResult, photos, levelIt }) {
  const sides = ['front', 'back'].filter(k => result[k]?.editor)
  const [st, setSt] = useState(() => Object.fromEntries(sides.map(k => [k, initial(result[k])])))
  const [corners, setCorners] = useState(() => Object.fromEntries(['front', 'back'].filter(k => result[k]?.quad).map(k => [k, result[k].quad])))
  const [showCorners, setShowCorners] = useState(false)
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [answers, setAnswers] = useState({})   // the person's own look at the surface: { front: { scratches, dents }, back: {...} }; {} = skipped
  const steps = result.result.subscores.centering?.steps || { front: [], back: [] }
  const patch = (k, p) => setSt(s => ({ ...s, [k]: { ...s[k], ...p } }))
  const changed = k => st[k] && !sameLines(st[k].lines, st[k].original)
  const toSend = k => st[k] && (st[k].noBorder || ((changed(k) || !result[k].editor.measured) && st[k].confirmed))
  const anything = sides.some(toSend)

  async function update(list = answers) {
    setBusy('lines'); setErr(''); setMsg('')
    try {
      const body = { answers: list }
      for (const k of ['front', 'back']) {
        if (!result[k]) { body[k] = null; continue }
        const entry = { measure: result[k].measure }
        if (st[k] && toSend(k)) { entry.size = result[k].editor.size; entry.lines = st[k].noBorder ? { none: true } : toServer(st[k].lines) }
        body[k] = entry
      }
      const data = await postJson('/grade-adjust', body)
      setResult(r => ({ ...r, result: data.result }))
      setMsg(sides.some(toSend) ? `${nowGrade(data.result)} The centering now uses your lines.` : nowGrade(data.result))
    } catch (e) { setErr(e.message) } finally { setBusy('') }
  }

  async function flatten(k) {
    setBusy(`corners-${k}`); setErr(''); setMsg('')
    try {
      const form = new FormData()
      form.append('image', photos[k].file)
      form.append('side', k)
      form.append('level', levelIt ? '1' : '0')
      form.append('hint', JSON.stringify(corners[k]))
      const res = await apiFetch('/grade-photo', { method: 'POST', body: form })
      const gate = await res.json().catch(() => null)
      if (!res.ok || !gate || gate.error) throw new Error(gate?.error || 'Something went wrong. Please try again.')
      if (!gate.ok) throw new Error(`With those corners the photo could not be used: ${gate.problems?.[0]?.text || 'try moving them closer to the real corners.'}`)
      const next = { ...result, [k]: gate }
      const body = { answers }
      for (const s of ['front', 'back']) body[s] = next[s] ? { measure: next[s].measure } : null
      const data = await postJson('/grade-adjust', body)
      setResult({ ...next, result: data.result })
      setSt(s => ({ ...s, [k]: initial(gate) }))
      setCorners(c => ({ ...c, [k]: gate.quad || c[k] }))
      setMsg(`${nowGrade(data.result)} The ${k} was flattened again from your corners.`)
    } catch (e) { setErr(e.message) } finally { setBusy('') }
  }

  async function changeAnswers(next) {
    setAnswers(next)
    await update(next)
  }

  return (
    <>
    {sides.length > 0 && <section className="glass rounded-panel p-5 sm:p-6 mb-6" aria-labelledby="adjust-h">
      <h2 id="adjust-h" className="font-semibold text-lg">Check the lines</h2>
      <p className="text-sm text-chalk-soft mt-1 mb-4 max-w-2xl">
        Photos can be off by a few points. If a line is not on the card&apos;s edge or on the end of the printed border, move it and the centering is worked out again.
        Moving lines changes <strong className="text-chalk">centering only</strong>. Nothing is saved.
      </p>
      <div className="grid md:grid-cols-2 gap-6">
        {sides.map(k => (
          <CenteringEditor
            key={k} label={k} editor={result[k].editor} lines={st[k].lines}
            steps={steps[k]} floor={k === 'back' ? 3 : 2}
            measured={result[k].editor.measured} confirmed={st[k].confirmed} noBorder={st[k].noBorder}
            changed={changed(k)}
            onLines={lines => patch(k, { lines })}
            onConfirm={() => { if (!st[k].confirmed) patch(k, { confirmed: true }) }}
            onNoBorder={on => patch(k, { noBorder: on, confirmed: on ? true : result[k].editor.measured })}
            onReset={() => setSt(s => ({ ...s, [k]: initial(result[k]) }))}
          />
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-3 mt-5">
        <button type="button" className={btn.primary} disabled={!anything || !!busy} onClick={() => update()} data-testid="adjust-update">
          {busy === 'lines' ? 'Working it out…' : 'Update my grade'}
        </button>
        {!anything && <p className="text-sm text-chalk-soft">Move a line (or confirm the guess) to update the grade.</p>}
      </div>

      {Object.keys(corners).length > 0 && (
        <div className="mt-6 pt-5 border-t border-chalk/15">
          <button type="button" className={btn.secondary} aria-expanded={showCorners} onClick={() => setShowCorners(v => !v)} data-testid="toggle-corners">
            {showCorners ? 'Hide the corners' : 'The outline is off? Move the card’s corners'}
          </button>
          {showCorners && (
            <div className="grid md:grid-cols-2 gap-6 mt-4">
              {Object.keys(corners).filter(k => photos[k]?.url && photos[k]?.file).map(k => (
                <CornerEditor
                  key={k} label={k} url={photos[k].url} corners={corners[k]}
                  onCorners={c => setCorners(o => ({ ...o, [k]: c }))}
                  onApply={() => flatten(k)} onReset={() => setCorners(o => ({ ...o, [k]: result[k].quad }))}
                  busy={busy === `corners-${k}`}
                  changed={JSON.stringify(corners[k]) !== JSON.stringify(result[k].quad)}
                />
              ))}
            </div>
          )}
        </div>
      )}
    </section>}
    <GradeSurface answers={answers} onChange={changeAnswers} busy={!!busy} surface={result.result.subscores.surface} sides={['front', 'back'].filter(k => result[k])} />
    <div aria-live="polite" className="mb-4">
      {msg && <p className="text-sm text-up-bright" data-testid="adjust-msg">{msg}</p>}
      {err && <p className="text-sm text-down-bright" role="alert" data-testid="adjust-err">{err}</p>}
    </div>
    </>
  )
}
