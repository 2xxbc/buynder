import { useState, useRef, useEffect } from 'react'
import { apiFetch } from '../config'
import { btn } from './ui'
import { shrinkPhoto } from '../shrinkPhoto'
import GuidedCamera from './GuidedCamera'
import GradeAdjust from './GradeAdjust'
import WorthGrading from './WorthGrading'
import { cameraProblem } from './camera'
import { SaveCheck, SavedChecks } from './GradeLog'

// Grade check: FRONT photo, then BACK photo, each checked on the spot (blur, glare, tilt, size, corners, right side),
// then an estimated grade with sub-scores. The measuring happens on the server (ml/grading.py + grade_combine.py).
// It is an estimate, never an official grade, and the page says so.

// "corners", "corners and edges", "centering, corners and edges"
const listed = words => (words.length > 1 ? `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}` : words.join(''))

// What the picture of one side says. `marks` = how many circles and boxes the server drew; with none it must not sound like a clean bill of health.
function marksText(marks, unchecked = []) {
  const missed = unchecked.length ? `${listed(unchecked)} could not be checked` : ''
  if (marks > 0) return { caption: `problem spots are circled${missed ? `. Also, ${missed}` : ''}`, alt: `with problem spots circled${missed ? `; ${missed}` : ''}` }
  if (missed) return { caption: `${missed}. Nothing is circled`, alt: `with nothing circled; ${missed}` }
  if (marks === 0) return { caption: 'no problem spots found', alt: 'with no problem spots found' }
  return { caption: 'the straightened photo', alt: 'straightened' }          // no count from the server: claim nothing
}

const SUBS = [
  ['centering', 'Centering'],
  ['corners', 'Corners'],
  ['edges', 'Edges'],
  ['surface', 'Surface'],
]
const CONF = { high: 'High confidence', medium: 'Medium confidence', low: 'Low confidence' }
const CONDITION = { NM: 'Near mint', LP: 'Lightly played', MP: 'Moderately played', HP: 'Heavily played', DMG: 'Damaged' }

const TIPS = [
  'Take the card out of its sleeve or top-loader (plastic causes glare and soft edges).',
  'Lay it flat on a plain, even surface that differs in colour from the card’s border: white or light grey paper for a dark or coloured border, a dark cloth for a white or silver one. No wood grain or patterns.',
  'Hold the phone straight above the card, not at an angle.',
  'Fill most of the frame, with all four corners in view.',
  'Use daylight or a lamp. Flash is okay, but light from the side shows scratches better. A bright spot hides what is under it, so we leave that part out and say so.',
  'Tap the screen to focus, then hold still.',
]

const TIMEOUT_MS = 60000
const LEVEL_IT_KEY = 'gradeLevelIt'

function readLevelIt() {
  try { return localStorage.getItem(LEVEL_IT_KEY) !== '0' } catch { return true }          // on unless the person turned it off
}

// POST a form and give back the JSON, or throw an Error whose text says what really went wrong:
// no connection, too slow (our own 60 s limit), a photo too big (413), a busy server or any reply that is not JSON.
async function sendForm(path, form) {
  const ctl = new AbortController()
  const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS)
  let res
  try {
    res = await apiFetch(path, { method: 'POST', body: form, signal: ctl.signal })
  } catch (e) {
    if (e?.name === 'AbortError') throw new Error('This is taking too long (over a minute). Check your connection and try again.')
    throw new Error('Could not reach the server. Check your connection and try again.')
  } finally {
    clearTimeout(timer)
  }
  let data = null
  try { data = await res.json() } catch { /* not JSON: handled below */ }
  if (data === null) {
    if (res.status === 413) throw new Error('That photo is too big to send. Please try again with a smaller photo.')
    if (res.status === 429) throw new Error('Too many tries in a row. Wait a minute and try again.')
    if (res.status >= 500) throw new Error(`The server took too long or is busy (error ${res.status}). Please try again in a moment.`)
    throw new Error(`The server sent a reply the page could not read (error ${res.status}). Please try again.`)
  }
  if (res.status === 413 && !data.error) data.error = 'That photo is too big to send. Please try again with a smaller photo.'
  return { res, data }
}

const SOFT_CODES = ['too_small', 'blurry', 'glare']   // the only problems a person may carry on with (never a cut-off card, a tilt or unclear edges)
const CORNER_AT = { 'top left': 0, 'top right': 1, 'bottom right': 2, 'bottom left': 3 }

function PhotoTips() {
  return (
    <details open className="mt-3 rounded-[14px] bg-chalk/[0.06] border border-stage-line px-4 py-3" data-testid="photo-tips">
      <summary className="cursor-pointer font-semibold text-sm rounded focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-chalk">How to take a grading photo</summary>
      <ol className="list-decimal pl-5 mt-2 text-sm space-y-1 text-chalk-soft">
        {TIPS.map(t => <li key={t}>{t}</li>)}
      </ol>
    </details>
  )
}

function Disclaimer({ text }) {
  return (
    <p className="rounded-[14px] bg-chalk/[0.06] border border-stage-line px-4 py-3 text-sm" role="note">
      <strong>{text || 'Estimated grade, not an official grade. We are not affiliated with PSA.'}</strong>
    </p>
  )
}

function GradeCheck() {
  const [step, setStep] = useState('front')         // 'front' | 'back' | 'result'
  const [photos, setPhotos] = useState({ front: null, back: null })   // { file, url, gate }
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const [cameraOpen, setCameraOpen] = useState(false)
  const [cameraMsg, setCameraMsg] = useState('')
  const [levelIt, setLevelIt] = useState(readLevelIt)
  const headingRef = useRef(null)
  const reasonRef = useRef(null)

  // Move focus to the step's heading when the step changes, so keyboard and screen reader users land in the right place
  useEffect(() => { headingRef.current?.focus() }, [step])
  useEffect(() => () => { Object.values(photos).forEach(p => p?.url && URL.revokeObjectURL(p.url)) }, [])   // eslint-disable-line react-hooks/exhaustive-deps

  const side = step === 'back' ? 'back' : 'front'
  const current = photos[side]

  // After a failed photo, bring the reason into view and move focus to it (screen readers read it; the page does not jump when it is already visible)
  const gateNow = current?.gate
  useEffect(() => {
    const el = reasonRef.current
    if (!el) return
    el.focus({ preventScroll: true })
    el.scrollIntoView({ block: 'nearest' })
  }, [gateNow])

  function changeLevelIt(on) {
    setLevelIt(on)
    try { localStorage.setItem(LEVEL_IT_KEY, on ? '1' : '0') } catch { /* not remembered */ }
  }

  async function pick(file, hint, lenient = false) {
    if (!file) return
    setBusy(true)
    setError('')
    if (photos[side]?.url) URL.revokeObjectURL(photos[side].url)
    const url = URL.createObjectURL(file)
    setPhotos(p => ({ ...p, [side]: { file, url, gate: null, hint, lenient } }))
    try {
      const small = await shrinkPhoto(file)                    // about 300 KB to 1.5 MB instead of 5 to 15 MB
      setPhotos(p => ({ ...p, [side]: { file: small, url, gate: null, hint, lenient } }))
      const form = new FormData()
      form.append('image', small)
      form.append('side', side)
      form.append('level', levelIt ? '1' : '0')
      if (hint) form.append('hint', JSON.stringify(hint))
      if (lenient) form.append('lenient', '1')
      const { res, data } = await sendForm('/grade-photo', form)
      if (!res.ok || data.error) { setError(data.error || 'Something went wrong. Please try again.'); setPhotos(p => ({ ...p, [side]: null })); return }
      setPhotos(p => ({ ...p, [side]: { file: small, url, gate: data, hint, lenient } }))
    } catch (e) {
      setError(e.message)
      setPhotos(p => ({ ...p, [side]: null }))
    } finally {
      setBusy(false)
    }
  }

  async function grade(withBack) {
    setBusy(true)
    setError('')
    try {
      const form = new FormData()
      form.append('front', photos.front.file)
      form.append('level', levelIt ? '1' : '0')
      if (photos.front.hint) form.append('front_hint', JSON.stringify(photos.front.hint))
      if (photos.front.lenient) form.append('front_lenient', '1')
      if (withBack && photos.back) { form.append('back', photos.back.file); if (photos.back.hint) form.append('back_hint', JSON.stringify(photos.back.hint)); if (photos.back.lenient) form.append('back_lenient', '1') }
      const { res, data } = await sendForm('/grade-check', form)
      if (!res.ok || data.error) { setError(data.error || 'Something went wrong. Please try again.'); return }
      if (!data.ok && !data.result) {                 // a photo failed the check after all: show it and go back to that photo
        const bad = ['front', 'back'].find(s => data[s] && !data[s].ok)
        if (bad) setPhotos(p => ({ ...p, [bad]: { ...p[bad], gate: data[bad] } }))
        setStep(bad || 'front')
        return
      }
      if (!data.ok) { setError(data.result?.error || 'Nothing could be measured. Retake both photos in good light, on a plain, even surface that differs in colour from the card’s border.'); return }
      setResult(data)
      setStep('result')
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  function startOver() {
    Object.values(photos).forEach(p => p?.url && URL.revokeObjectURL(p.url))
    setPhotos({ front: null, back: null })
    setResult(null)
    setError('')
    setStep('front')
  }

  if (step === 'result' && result) {
    const r = result.result
    return (
      <>
        <h1 ref={headingRef} tabIndex={-1} className="font-display text-3xl sm:text-4xl font-semibold tracking-tight outline-none">Grade check result</h1>
        <div className="mt-4 mb-6 max-w-2xl"><Disclaimer text={r.disclaimer} /></div>

        <section className="glass rounded-panel p-5 sm:p-6 mb-6" aria-labelledby="grade-est">
          <h2 id="grade-est" className="sr-only">Estimated grade</h2>
          {r.crease?.suspected ? (
            <div data-testid="crease-headline">
              <p className="text-2xl font-semibold">A possible crease was found</p>
              <p className="mt-2 text-chalk-soft">The grade cannot be trusted until you check the card for a crease. A crease cannot be measured from these photos, so there is no single grade here.</p>
              <ul className="mt-3 space-y-1">
                <li><strong className="tabular-nums">No crease:</strong> about {r.crease.without}/10 (likely {r.crease.range_without[0]} to {r.crease.range_without[1]})</li>
                <li><strong className="tabular-nums">A long crease:</strong> about {r.crease.with}/10 or lower</li>
              </ul>
            </div>
          ) : (
          <div className="flex items-end gap-4 flex-wrap">
            <p className="font-display text-6xl font-semibold tabular-nums" aria-label={`Estimated grade ${r.grade} out of 10`}>{r.grade}<span className="text-2xl text-chalk-soft">/10</span></p>
            <div className="pb-2">
              <p className="text-lg font-semibold">Likely {r.range[0]} to {r.range[1]}</p>
              <p className="text-sm text-chalk-soft">{CONF[r.confidence]} · looks like {CONDITION[r.condition] || r.condition} condition</p>
            </div>
          </div>
          )}
          {r.asks?.length > 0 && (
            <ul className="mt-4 list-disc pl-5 text-sm space-y-1">
              {r.asks.map(a => <li key={a}>{a}</li>)}
            </ul>
          )}
          <p className="mt-4 text-sm text-chalk-soft">{r.limits}</p>
        </section>

        <section className="grid sm:grid-cols-2 gap-4 mb-6" aria-label="Sub-scores">
          {SUBS.map(([key, name]) => {
            const s = r.subscores[key]
            return (
              <div key={key} className="glass rounded-panel p-5">
                <div className="flex items-baseline justify-between gap-3">
                  <h3 className="font-semibold">{name}</h3>
                  <p className="font-display text-2xl tabular-nums" aria-label={s.score == null ? `${name} not measured` : `${name} ${s.score} out of 10`}>{s.score ?? '—'}<span className="text-sm text-chalk-soft">{s.score == null ? '' : '/10'}</span></p>
                </div>
                {s.cap_note && <p className="mt-2 text-sm font-semibold">{s.cap_note}</p>}
                <p className="mt-2 text-sm text-chalk-soft">{s.text}</p>
              </div>
            )
          })}
        </section>

        <SaveCheck result={r} />
        <section className="grid sm:grid-cols-2 gap-4 mb-6" aria-label="Where problems were found">
          {['front', 'back'].filter(k => result[k]).map(k => {
            const words = marksText(result[k].marks, r.unchecked?.[k])
            return (
              <figure key={k} className="glass rounded-panel p-5">
                <figcaption className="font-semibold mb-3"><span className="capitalize">{k}</span>: {words.caption}</figcaption>
                {result[k].annotated && <img src={result[k].annotated} alt={`Straightened ${k} of the card, ${words.alt}`} className="w-full max-w-xs mx-auto rounded-[10px]" />}
              </figure>
            )
          })}
        </section>
        <GradeAdjust result={result} setResult={setResult} photos={photos} levelIt={levelIt} />
        <WorthGrading result={r} />
        <button type="button" onClick={startOver} className={btn.primary}>Check another card</button>
      </>
    )
  }

  const ready = current?.gate?.ok
  const problems = current?.gate && !current.gate.ok ? current.gate.problems : []
  // Carry on only when the whole card is in view (nothing cut off, not tilted, edges clear): every problem is one of the soft ones
  const canCarryOn = problems.length > 0 && problems.every(p => SOFT_CODES.includes(p.code)) && !current?.lenient && Boolean(current?.file)
  const unseenAt = (current?.gate?.unseen || []).map(n => CORNER_AT[n]).filter(i => i !== undefined)
  function carryOn() { pick(current.file, current.hint, true) }
  const retake = problems.length > 0 && !busy                  // after a failed photo the reason comes first, right under the heading, with the photo under it
  const reasonBox = retake && (
          <div role="alert" ref={reasonRef} tabIndex={-1} data-testid="retake-box" className="mt-3 outline-none focus-visible:outline-2 focus-visible:outline-chalk rounded-[14px] bg-chalk/[0.06] border border-stage-line px-4 py-3">
            <p className="font-semibold mb-1">Please retake this photo</p>
            <p className="text-sm" data-testid="retake-reason">{problems[0].text}</p>
            {problems.length > 1 && <p className="mt-1 text-sm text-chalk-soft">{problems.length - 1} more {problems.length === 2 ? 'thing' : 'things'} to check after this one.</p>}
            {canCarryOn && (
              <div className="mt-3 text-sm" data-testid="carry-on">
                <p className="text-chalk-soft">The whole card is in the picture, so we can still read what is there. The grade will be held lower and the range wider, and the result will say so.</p>
                <button type="button" onClick={carryOn} className={`${btn.secondary} mt-2`}>Carry on with this photo</button>
              </div>
            )}
          </div>
  )
  const photoBlock = current && !busy && (
          <div className={retake ? '' : 'mt-5'}>
            {/* Always the owner's own photo, never a stretched crop. When the card's outline was found it is drawn on top. */}
            <div className="relative inline-block max-w-full align-top leading-[0]" data-testid="photo-wrap">
              <img src={current.url} alt={`Your ${side} photo`} className={`block max-w-full rounded-[14px] ${retake ? (canCarryOn ? 'max-h-24 sm:max-h-44' : 'max-h-28 sm:max-h-56') : 'max-h-72'}`} />
              {current.gate?.outline?.length === 4 && (
                <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true" className="absolute inset-0 w-full h-full pointer-events-none">
                  <polygon points={current.gate.outline.map(([x, y]) => `${x},${y}`).join(' ')} fill="none"
                    stroke="var(--color-volt)" strokeWidth="3" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
                </svg>
              )}
              {unseenAt.length > 0 && current.gate?.outline?.length === 4 && unseenAt.map(i => {
                const [x, y] = current.gate.outline[i]
                const cx = Math.min(1, Math.max(0, x)), cy = Math.min(1, Math.max(0, y))
                return <span key={i} data-testid="unseen-corner" aria-hidden="true" className="absolute w-6 h-6 -translate-x-1/2 -translate-y-1/2 rounded-full border-[3px] border-down-bright bg-down-bright/25 pointer-events-none"
                  style={{ left: `${cx * 100}%`, top: `${cy * 100}%` }} />
              })}
            </div>
            {unseenAt.length > 0 && <p className="mt-1 text-sm text-chalk-soft" data-testid="unseen-note">Red rings mark the corners the picture cut off.</p>}
            {current.gate?.leveled && current.gate.flat && (
              <figure className="mt-4 max-w-xs" data-testid="leveled">
                <img src={current.gate.flat} alt={`Your ${side} photo after leveling`} className="block max-h-72 max-w-full rounded-[14px]" />
                <figcaption className="mt-2 text-sm text-chalk-soft">
                  <strong className="text-chalk">We leveled this photo</strong> (it was tilted about {Math.round(current.gate.tilt)}°). {current.gate.tilt > 12 ? 'The result is less exact, so the range will be wider. ' : ''}A flat photo is still the most exact.
                </figcaption>
              </figure>
            )}
            {ready && !current.gate?.soft?.length && <p role="status" className="mt-3 text-sm text-up-bright font-semibold">The {side} photo looks good.</p>}
            {ready && current.gate?.soft?.length > 0 && <p role="status" data-testid="carried-on" className="mt-3 text-sm font-semibold">Carrying on with this {side} photo. {current.gate.soft[0].text} A better photo gives a more exact grade.</p>}
            {ready && current.gate?.leveled && <button type="button" onClick={() => setCameraOpen(true)} className={`${btn.secondary} mt-3`}>Retake it flat</button>}
          </div>
  )
  return (
    <>
      <h1 ref={headingRef} tabIndex={-1} className={`font-display font-semibold tracking-tight outline-none ${retake ? 'text-xl sm:text-4xl' : 'text-3xl sm:text-4xl'}`}>
        Grade check: {step === 'front' ? 'front of the card' : 'back of the card'}
      </h1>
      {reasonBox}
      {retake && <div className="mt-3">{photoBlock}</div>}
      {!retake && (
        <>
      <p className="text-chalk-soft mt-2 mb-4 max-w-2xl">
        Step {step === 'front' ? 1 : 2} of 2. Take the card out of its sleeve, lay it flat on a plain, even surface that differs in colour from the card’s border, and photograph it from straight above with good light. Flash is okay, but a bright spot hides what is under it. Keep all four corners in the picture.
      </p>
      <div className="mb-6 max-w-2xl"><Disclaimer /></div>
        </>
      )}

      <section className="glass rounded-panel p-5 sm:p-6 mb-8" aria-busy={busy}>
        <div className="flex flex-col sm:flex-row gap-3">
          {!cameraProblem() && (
            <button type="button" disabled={busy} onClick={() => { setCameraMsg(''); setCameraOpen(true) }} className={`${btn.primary} flex-1 py-3.5`} data-testid="open-camera">
              {current ? `Retake the ${side} with the camera` : `Open the camera for the ${side}`}
            </button>
          )}
          <label className={`${cameraProblem() ? btn.primary : btn.secondary} flex-1 py-3.5 cursor-pointer focus-within:outline-2 focus-within:outline-offset-[3px] focus-within:outline-chalk`}>
            {current ? `Choose another ${side} photo` : 'Choose a photo'}
            {/* No capture attribute: it makes an iPhone open only the camera. Without it the phone offers photo library, take photo and files. */}
            <input type="file" accept="image/*" className="sr-only" disabled={busy}
              onChange={e => { pick(e.target.files[0], null); e.target.value = '' }} />
          </label>
          {step === 'back' && (
            <button type="button" onClick={() => { setStep('front') }} className={`${btn.secondary} flex-1 py-3.5`}>Back to the front photo</button>
          )}
        </div>
        <label className="mt-4 flex items-start gap-3 cursor-pointer text-sm">
          <input type="checkbox" checked={levelIt} onChange={e => changeLevelIt(e.target.checked)} className="mt-0.5 w-5 h-5 accent-[var(--color-volt)] shrink-0" data-testid="level-it" />
          <span><strong>Level it for me.</strong> <span className="text-chalk-soft">If the photo is a little tilted, we flatten it before measuring and show you the flattened card. A very tilted photo is still refused.</span></span>
        </label>
        {cameraMsg && <p role="status" data-testid="camera-message" className="mt-3 text-sm text-chalk-soft">{cameraMsg}</p>}

        {busy && <p role="status" className="mt-4 text-sm text-chalk-soft">Checking your photo…</p>}
        {error && <p role="alert" className="mt-4 rounded-[14px] bg-chalk/[0.06] border border-stage-line px-4 py-3 text-sm text-down-bright">{error}</p>}

        {problems.length > 0 && !busy && <PhotoTips />}

        {!retake && photoBlock}

        {ready && !busy && step === 'front' && (
          <div className="mt-5 flex flex-col sm:flex-row gap-3">
            <button type="button" onClick={() => setStep('back')} className={`${btn.primary} flex-1`}>Next: photo of the back</button>
          </div>
        )}
        {ready && !busy && step === 'back' && (
          <div className="mt-5 flex flex-col sm:flex-row gap-3">
            <button type="button" onClick={() => grade(true)} className={`${btn.primary} flex-1`}>Get the estimated grade</button>
          </div>
        )}
        {step === 'back' && !current && photos.front?.gate?.ok && !busy && (
          <p className="mt-4 text-sm">
            No back photo?{' '}
            <button type="button" onClick={() => grade(false)} className="underline underline-offset-4 font-semibold">Estimate from the front only</button>
            {' '}(less accurate: whitening and scratches show best on the back).
          </p>
        )}
      </section>
      {step === 'front' && !current && <SavedChecks />}
      {cameraOpen && (
        <GuidedCamera side={side}
          onClose={() => setCameraOpen(false)}
          onUnavailable={msg => { setCameraOpen(false); setCameraMsg(msg) }}
          onCapture={(file, hint) => { setCameraOpen(false); pick(file, hint) }} />
      )}
    </>
  )
}

export default GradeCheck
