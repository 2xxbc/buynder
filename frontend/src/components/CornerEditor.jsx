import { useRef, useState, useEffect } from 'react'
import { btn } from './ui'

// The four corners the grader used, on the person's OWN photo. Drag a corner (or focus it and use the arrow keys) and press "Flatten again": the
// server flattens the photo from these corners (as a hint: it still checks real edges, so a bad photo can not pass because of it).
//   props: label, url (the person's photo), corners ([[x, y] x4] as 0..1 of the photo: TL, TR, BR, BL), onCorners(c), onApply(), onReset(), busy, changed

const TARGET = 44
const LOUPE = 120
const ZOOM = 3
const NAMES = ['top left', 'top right', 'bottom right', 'bottom left']

export default function CornerEditor({ label, url, corners, onCorners, onApply, onReset, busy, changed }) {
  const boxRef = useRef(null)
  const [natural, setNatural] = useState(null)         // [w, h] of the photo
  const [shown, setShown] = useState(320)
  const [active, setActive] = useState(null)
  const [pos, setPos] = useState(null)

  useEffect(() => {
    const el = boxRef.current
    if (!el) return undefined
    const read = () => setShown(el.getBoundingClientRect().width || 320)
    read()
    if (typeof ResizeObserver === 'undefined') return undefined
    const ro = new ResizeObserver(read)
    ro.observe(el)
    return () => ro.disconnect()
  }, [natural])

  const w = natural ? natural[0] : 4, h = natural ? natural[1] : 3
  const k = shown / w
  const hit = TARGET / k
  const toFrac = e => {
    const r = boxRef.current.getBoundingClientRect()
    return [Math.min(1.02, Math.max(-0.02, (e.clientX - r.left) / r.width)), Math.min(1.02, Math.max(-0.02, (e.clientY - r.top) / r.height))]
  }
  const setCorner = (i, p) => { const c = corners.map(q => q.slice()); c[i] = p; onCorners(c) }

  function onKey(i, e) {
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]
    if (!d) return
    e.preventDefault()
    const step = (e.shiftKey ? 10 : 1) / Math.max(w, h)
    setCorner(i, [Math.min(1.02, Math.max(-0.02, corners[i][0] + d[0] * step)), Math.min(1.02, Math.max(-0.02, corners[i][1] + d[1] * step))])
  }

  const loupe = pos && active != null ? {
    width: LOUPE, height: LOUPE, [pos[0] < 0.5 ? 'right' : 'left']: 8, top: 8,
    backgroundImage: `url(${url})`, backgroundRepeat: 'no-repeat',
    backgroundSize: `${shown * ZOOM}px ${shown * (h / w) * ZOOM}px`,
    backgroundPosition: `${LOUPE / 2 - pos[0] * shown * ZOOM}px ${LOUPE / 2 - pos[1] * shown * (h / w) * ZOOM}px`,
  } : null

  return (
    <div>
      <h3 className="font-semibold capitalize mb-2">{label}: the card&apos;s four corners</h3>
      <div className="relative mx-auto select-none" style={{ maxWidth: 520 }}>
        <div ref={boxRef} className="relative" style={{ aspectRatio: `${w} / ${h}` }} data-testid={`corners-${label}`}>
          <img src={url} alt={`Your ${label} photo with the four corners the grader used`} className="absolute inset-0 w-full h-full" draggable="false"
            onLoad={e => setNatural([e.currentTarget.naturalWidth || 4, e.currentTarget.naturalHeight || 3])} />
          <svg viewBox={`0 0 ${w} ${h}`} className="absolute inset-0 w-full h-full" role="group" aria-label={`${label} corners`}>
            <polygon points={corners.map(([x, y]) => `${x * w},${y * h}`).join(' ')} fill="rgba(111,211,154,0.12)" stroke="#6FD39A" strokeWidth={2 / k} />
            {corners.map(([x, y], i) => (
              <g key={i}>
                <circle cx={x * w} cy={y * h} r={7 / k} fill="#6FD39A" stroke="#1B1719" strokeWidth={1.5 / k} />
                <circle
                  cx={x * w} cy={y * h} r={hit / 2} fill="transparent"
                  style={{ touchAction: 'none', cursor: 'grab', outline: 'none' }}
                  role="slider" tabIndex={0} aria-label={`${label}, ${NAMES[i]} corner`} aria-valuetext={`${Math.round(x * 100)} percent across, ${Math.round(y * 100)} percent down`}
                  data-testid={`corner-${label}-${i}`}
                  onPointerDown={e => { e.preventDefault(); e.currentTarget.setPointerCapture?.(e.pointerId); setActive(i); const p = toFrac(e); setPos(p); setCorner(i, p) }}
                  onPointerMove={e => { if (active === i) { const p = toFrac(e); setPos(p); setCorner(i, p) } }}
                  onPointerUp={() => { setActive(null); setPos(null) }}
                  onPointerCancel={() => { setActive(null); setPos(null) }}
                  onKeyDown={e => onKey(i, e)}
                  onFocus={e => { e.currentTarget.previousSibling?.setAttribute('stroke', '#F2EEE8') }}
                  onBlur={e => { e.currentTarget.previousSibling?.setAttribute('stroke', '#1B1719') }}
                />
              </g>
            ))}
          </svg>
        </div>
        {loupe && <div className="absolute rounded-[10px] border-2 border-chalk shadow-float pointer-events-none overflow-hidden" style={loupe} aria-hidden="true" />}
      </div>
      <p className="text-xs text-chalk-soft mt-2">Drag each green dot onto the card&apos;s corner (or focus it and use the arrow keys). The photo is flattened again from these corners.</p>
      <div className="flex flex-wrap gap-2 mt-3">
        <button type="button" className={btn.primary} disabled={busy || !changed} onClick={onApply} data-testid={`flatten-${label}`}>{busy ? 'Flattening…' : 'Flatten again'}</button>
        <button type="button" className={btn.secondary} disabled={busy || !changed} onClick={onReset}>Put the corners back</button>
      </div>
    </div>
  )
}
