import { useEffect, useRef, useState, useCallback } from 'react'
import {
  cameraProblem, PROBLEM_TEXT, cameraErrorMessage, openCameraHighRes, stopStream, guideBox,
  captureSharpest, outlineCorners, frameAdvice, leanDegrees, leanWords, askForTilt, LEVEL_OK_DEGREES,
} from './camera'
import { assessFrame } from './cardInView'

// In-page camera for the Grade check: the card outline (63:88, rounded corners, corner marks) over the live picture,
// one short help line, an optional level guide, and a shutter that is never blocked by advice.
// The outline turns green with "Full card in view" only when all four sides were seen for a moment (cardInView.js); otherwise ONE plain tip.
// On the shutter it takes a few frames and hands back the sharpest. It hands back the FULL-SIZE frame and the outline position (the server only uses that as a place to look).

const LEVEL_KEY = 'gradeLevelGuide'

function readLevelChoice() {
  try { return localStorage.getItem(LEVEL_KEY) === '1' } catch { return false }
}
function saveLevelChoice(on) {
  try { localStorage.setItem(LEVEL_KEY, on ? '1' : '0') } catch { /* private mode: the choice just is not remembered */ }
}

export default function GuidedCamera({ side, onCapture, onClose, onUnavailable }) {
  const videoRef = useRef(null)
  const streamRef = useRef(null)
  const dialogRef = useRef(null)
  const [size, setSize] = useState(null)               // { w, h } of the video
  const [starting, setStarting] = useState(true)
  const [advice, setAdvice] = useState('')
  const [inView, setInView] = useState(false)           // all four sides seen on two checks in a row
  const [tip, setTip] = useState('')                    // the one thing to fix about where the card is
  const [levelOn, setLevelOn] = useState(readLevelChoice)
  const [tiltNote, setTiltNote] = useState('')         // why the level guide is not running
  const [tilt, setTilt] = useState(null)               // { beta, gamma }
  const [busy, setBusy] = useState(false)

  const stop = useCallback(() => {
    stopStream(streamRef.current)
    streamRef.current = null
    if (videoRef.current) videoRef.current.srcObject = null
  }, [])

  // Open the camera; stop it on leaving, when the app is switched away, and after a capture.
  useEffect(() => {
    let cancelled = false
    const problem = cameraProblem()
    if (problem) { onUnavailable?.(PROBLEM_TEXT[problem]); return undefined }
    openCameraHighRes().then(stream => {
      if (cancelled) { stopStream(stream); return }
      streamRef.current = stream
      const v = videoRef.current
      v.srcObject = stream
      v.play?.().catch(() => {})
    }).catch(err => { if (!cancelled) onUnavailable?.(cameraErrorMessage(err)) })
    const onHide = () => { if (document.hidden) { stop(); onClose?.() } }
    document.addEventListener('visibilitychange', onHide)
    return () => { cancelled = true; document.removeEventListener('visibilitychange', onHide); stop() }
  }, [])                                              // eslint-disable-line react-hooks/exhaustive-deps

  // Esc closes; Tab stays inside the camera.
  useEffect(() => {
    const el = dialogRef.current
    el?.querySelector('button')?.focus()                  // keyboard users start inside the camera (the shutter takes over once it is ready)
    function onKey(e) {
      if (e.key === 'Escape') { e.preventDefault(); onClose?.(); return }
      if (e.key !== 'Tab' || !el) return
      const items = [...el.querySelectorAll('button, input, [tabindex="0"]')].filter(n => !n.disabled)
      if (!items.length) return
      const first = items[0], last = items[items.length - 1]
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  useEffect(() => { if (!starting) dialogRef.current?.querySelector('[data-shutter]')?.focus() }, [starting])

  // Advice (steady, light, glare) and "is the whole card in view?": a small grey sample of the whole frame twice a second.
  useEffect(() => {
    const W = 160
    const canvas = document.createElement('canvas')
    const ctx = canvas.getContext('2d', { willReadFrequently: true })
    let prev = null, streak = 0
    const id = setInterval(() => {
      const v = videoRef.current
      if (!v || !v.videoWidth) return
      const H = Math.max(8, Math.round((W * v.videoHeight) / v.videoWidth))
      if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; prev = null }
      ctx.drawImage(v, 0, 0, W, H)
      const px = ctx.getImageData(0, 0, W, H).data
      const grey = new Uint8Array(W * H)
      for (let i = 0; i < grey.length; i++) grey[i] = (px[i * 4] + px[i * 4 + 1] + px[i * 4 + 2]) / 3
      const general = frameAdvice(grey, prev)
      const seen = assessFrame(grey, W, H, guideBox(v.videoWidth, v.videoHeight))
      streak = seen.full && general !== 'Hold the phone still.' ? streak + 1 : 0
      setInView(streak >= 2)
      setTip(seen.full ? '' : seen.tip)
      setAdvice(general)
      prev = grey
    }, 500)
    return () => clearInterval(id)
  }, [])

  // The level guide: listen to the tilt sensor while the switch is on.
  useEffect(() => {
    if (!levelOn) return undefined
    let got = false
    const onOrient = e => { if (typeof e.beta === 'number' && typeof e.gamma === 'number') { got = true; setTilt({ beta: e.beta, gamma: e.gamma }) } }
    window.addEventListener('deviceorientation', onOrient)
    const t = setTimeout(() => { if (!got) setTiltNote('This device does not share its tilt sensor, so the level guide is off. The camera still works.') }, 2500)
    return () => { window.removeEventListener('deviceorientation', onOrient); clearTimeout(t) }
  }, [levelOn])

  async function toggleLevel() {
    if (levelOn) { setLevelOn(false); saveLevelChoice(false); setTiltNote(''); return }
    setTiltNote('')
    const answer = await askForTilt()                 // must run from the tap: iPhone shows its own permission question here
    if (answer === 'granted') { setLevelOn(true); saveLevelChoice(true) }
    else {
      setLevelOn(false)
      setTiltNote(answer === 'denied'
        ? 'Tilt access was not allowed, so the level guide is off. The camera still works. (You can allow it in the browser settings for this site.)'
        : 'This device does not have a tilt sensor, so the level guide is off. The camera still works.')
    }
  }

  async function shoot() {
    const v = videoRef.current
    if (!v?.videoWidth || busy) return
    setBusy(true)
    try {
      const box = guideBox(v.videoWidth, v.videoHeight)
      const { blob } = await captureSharpest(v, box)
      const file = new File([blob], `${side}.jpg`, { type: 'image/jpeg' })
      stop()
      onCapture(file, outlineCorners(box))
    } catch {
      setBusy(false)
      onUnavailable?.('The camera could not take the picture. Choose a photo instead.')
    }
  }

  const box = size ? guideBox(size.w, size.h) : null
  const live = levelOn ? tilt : null
  const lean = live ? leanDegrees(live.beta, live.gamma) : null
  const flat = lean !== null && lean <= LEVEL_OK_DEGREES
  const help = starting ? 'Starting the camera…'
    : inView ? 'Full card in view. Hold it there and take the photo.'
      : live ? leanWords(live.beta, live.gamma)
        : `Fit the ${side} of the card inside the outline.`
  const dot = live ? { x: Math.max(-1, Math.min(1, live.gamma / 30)), y: Math.max(-1, Math.min(1, -live.beta / 30)) } : { x: 0, y: 0 }

  return (
    <div ref={dialogRef} data-in-view={inView ? 'yes' : 'no'} role="dialog" aria-modal="true" aria-label={`Camera for the ${side} of the card`}
      data-testid="guided-camera"
      className="fixed inset-0 z-[70] bg-black text-white flex flex-col"
      style={{ paddingTop: 'env(safe-area-inset-top)', paddingBottom: 'env(safe-area-inset-bottom)', paddingLeft: 'env(safe-area-inset-left)', paddingRight: 'env(safe-area-inset-right)' }}>
      <div className="flex items-center justify-between px-4 py-3">
        <p className="font-semibold">Photo of the {side}</p>
        <button type="button" onClick={onClose} aria-label="Close the camera"
          className="min-h-11 min-w-11 rounded-full bg-white/15 text-xl leading-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white">×</button>
      </div>

      <div className="relative flex-1 min-h-0 overflow-hidden">
        <div className="absolute inset-0">
          <video ref={videoRef} playsInline muted autoPlay className="absolute inset-0 w-full h-full object-contain"
            onLoadedMetadata={e => { setSize({ w: e.target.videoWidth, h: e.target.videoHeight }); setStarting(false) }} />
          {box && (
            <svg viewBox={`0 0 ${size.w} ${size.h}`} className="absolute inset-0 w-full h-full pointer-events-none" preserveAspectRatio="xMidYMid meet" aria-hidden="true" data-testid="outline">
              {(() => {
                const x = box.x * size.w, y = box.y * size.h, w = box.w * size.w, h = box.h * size.h, r = w * 0.05
                const m = w * 0.12
                return (
                  <>
                    <path fillRule="evenodd" fill="rgba(0,0,0,0.55)"
                      d={`M0 0H${size.w}V${size.h}H0Z M${x + r} ${y}H${x + w - r}A${r} ${r} 0 0 1 ${x + w} ${y + r}V${y + h - r}A${r} ${r} 0 0 1 ${x + w - r} ${y + h}H${x + r}A${r} ${r} 0 0 1 ${x} ${y + h - r}V${y + r}A${r} ${r} 0 0 1 ${x + r} ${y}Z`} />
                    <rect x={x} y={y} width={w} height={h} rx={r} fill="none" stroke={inView ? 'rgb(111,211,154)' : 'white'} strokeOpacity={inView ? 1 : 0.5} strokeWidth={size.w * (inView ? 0.006 : 0.003)} />
                    {[[x, y, 1, 1], [x + w, y, -1, 1], [x + w, y + h, -1, -1], [x, y + h, 1, -1]].map(([cx, cy, sx, sy], i) => (
                      <path key={i} d={`M${cx} ${cy + sy * m}V${cy}H${cx + sx * m}`} fill="none" stroke={inView ? 'rgb(111,211,154)' : 'white'} strokeWidth={size.w * 0.008} strokeLinecap="round" strokeLinejoin="round" />
                    ))}
                  </>
                )
              })()}
            </svg>
          )}
          {live && (
            <div className="absolute top-3 right-3 w-16 h-16 rounded-full border-2 border-white/60 bg-black/40" aria-hidden="true" data-testid="level-bubble">
              <div className={`absolute w-4 h-4 rounded-full ${flat ? 'bg-up-bright' : 'bg-white'}`}
                style={{ left: `calc(50% + ${dot.x * 24}px - 8px)`, top: `calc(50% + ${dot.y * 24}px - 8px)` }} />
            </div>
          )}
        </div>
      </div>

      <div className="px-4 pt-3 pb-4 space-y-3">
        <p role="status" aria-live="polite" data-testid="camera-help" className={`text-center text-base font-semibold ${levelOn && flat ? 'text-up-bright' : ''}`}>{help}</p>
        <p aria-live="polite" data-testid="camera-advice" className="text-center text-sm text-white/80 min-h-5">{advice || tip}</p>
        {tiltNote && <p role="status" data-testid="tilt-note" className="text-center text-sm text-white/80">{tiltNote}</p>}
        <div className="flex items-center justify-between gap-3">
          <label className="flex items-center gap-2 min-h-11 text-sm cursor-pointer">
            <input type="checkbox" role="switch" checked={levelOn} onChange={toggleLevel} className="w-5 h-5 accent-white" />
            Level guide
          </label>
          <button type="button" data-shutter onClick={shoot} disabled={starting || busy} aria-label={`Take the ${side} photo`}
            className="w-[72px] h-[72px] rounded-full border-4 border-white bg-white/20 active:bg-white/50 disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white" />
          <span className="w-24" aria-hidden="true" />
        </div>
        <p className="text-xs text-white/70 text-center">The level guide uses your phone's tilt sensor. It only gives advice, the shutter is always on.</p>
      </div>
    </div>
  )
}
