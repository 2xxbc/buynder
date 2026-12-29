import { useRef, useState, useEffect } from 'react'
import { btn } from './ui'
import { LINES, isVertical, moveLine, shares, liveScore, limits } from './centeringLines'

// Draggable centering lines on the straightened picture: 8 lines per card (the card's outer edge and the printed border's inner edge on each side).
// Pointer (mouse, finger, pen) and keyboard both work; each line has a 44 px touch target; a zoomed view follows the finger so the line can be
// placed exactly; the page does not scroll while a line is dragged. Lines cannot cross each other or leave the picture.
//   props: label ('front' | 'back'), editor (server picture + positions), lines (current), onLines(lines), steps/floor (the score table),
//          measured (did the server measure the border?), confirmed, onConfirm(), noBorder, onNoBorder(bool), onReset(), changed (bool)

const TARGET = 44          // px: the smallest touch target
const LOUPE = 132          // px: the zoomed view
const ZOOM = 3

const COLOR = { outer: '#6FD39A', inner: '#FFB454' }      // up-bright and an amber that both read on light and dark cards

export default function CenteringEditor({ label, editor, lines, onLines, steps, floor, measured, confirmed, onConfirm, noBorder, onNoBorder, onReset, changed }) {
  const [w, h] = editor.size
  const boxRef = useRef(null)
  const [shown, setShown] = useState(320)              // the picture's width on screen, px
  const [active, setActive] = useState(null)           // index into LINES being dragged
  const [focus, setFocus] = useState(null)
  const [pos, setPos] = useState(null)                 // {x, y} of the finger in picture px, for the zoomed view

  useEffect(() => {
    const el = boxRef.current
    if (!el) return undefined
    const read = () => setShown(el.getBoundingClientRect().width || 320)
    read()
    if (typeof ResizeObserver === 'undefined') return undefined
    const ro = new ResizeObserver(read)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const k = shown / w                                   // screen px per picture px
  const hit = TARGET / k                                // the touch target in picture px
  const s = shares(lines)
  const score = liveScore(lines, steps, floor)

  function toPicture(e) {
    const r = boxRef.current.getBoundingClientRect()
    return { x: ((e.clientX - r.left) / r.width) * w, y: ((e.clientY - r.top) / r.height) * h }
  }

  function dragTo(idx, e) {
    const [group, side] = LINES[idx]
    const p = toPicture(e)
    setPos(p)
    onLines(moveLine(lines, group, side, isVertical(side) ? p.x : p.y, editor.size))
    onConfirm?.()
  }

  function onKey(idx, e) {
    const [group, side] = LINES[idx]
    const vertical = isVertical(side)
    const back = vertical ? 'ArrowLeft' : 'ArrowUp', fwd = vertical ? 'ArrowRight' : 'ArrowDown'
    if (e.key !== back && e.key !== fwd) return
    e.preventDefault()
    const step = (e.shiftKey ? 10 : 1) * (e.key === fwd ? 1 : -1)
    onLines(moveLine(lines, group, side, lines[group][side] + step, editor.size))
    onConfirm?.()
  }

  const loupeStyle = pos && active != null ? (() => {
    const left = pos.x * k < shown / 2
    return {
      width: LOUPE, height: LOUPE, [left ? 'right' : 'left']: 8, top: 8,
      backgroundImage: `url(${editor.image})`, backgroundRepeat: 'no-repeat',
      backgroundSize: `${w * k * ZOOM}px ${h * k * ZOOM}px`,
      backgroundPosition: `${LOUPE / 2 - pos.x * k * ZOOM}px ${LOUPE / 2 - pos.y * k * ZOOM}px`,
    }
  })() : null

  return (
    <div>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 mb-2">
        <h3 className="font-semibold capitalize">{label}</h3>
        {noBorder
          ? <p className="text-sm text-chalk-soft">No border: centering is not counted</p>
          : <p className="text-sm tabular-nums" aria-live="polite" data-testid={`live-${label}`}>
              Left/right {s.lr ? `${s.lr[0]}/${s.lr[1]}` : '—'}, top/bottom {s.tb ? `${s.tb[0]}/${s.tb[1]}` : '—'}
              {confirmed || measured ? <>, centering {score ?? '—'}/10</> : <>, not counted yet</>}
            </p>}
      </div>

      {!measured && !confirmed && !noBorder && (
        <p className="text-sm mb-2 text-chalk-soft" data-testid={`guess-${label}`}>
          The border could not be measured on this photo, so the amber lines start at a guess. Move them onto the border&apos;s inner edge, then press &quot;These lines are right&quot;. Until then centering is not counted.
        </p>
      )}

      <div className="relative mx-auto select-none" style={{ maxWidth: 520 }}>
        <div ref={boxRef} className={`relative ${noBorder ? 'opacity-60' : ''}`} style={{ aspectRatio: `${w} / ${h}` }} data-testid={`editor-${label}`}>
          <img src={editor.image} alt={`Straightened ${label} of the card, with the centering lines on it`} className="absolute inset-0 w-full h-full" draggable="false" />
          {!noBorder && (
            <svg viewBox={`0 0 ${w} ${h}`} className="absolute inset-0 w-full h-full" role="group" aria-label={`${label} centering lines`}>
              {LINES.map(([group, side, name], idx) => {
                const v = lines[group][side]
                const vertical = isVertical(side)
                const col = COLOR[group]
                const isOn = active === idx || focus === idx
                return (
                  <g key={idx}>
                    {vertical
                      ? <line x1={v} x2={v} y1={0} y2={h} stroke={col} strokeWidth={(isOn ? 3 : 1.5) / k} />
                      : <line y1={v} y2={v} x1={0} x2={w} stroke={col} strokeWidth={(isOn ? 3 : 1.5) / k} />}
                    <rect
                      {...(vertical ? { x: v - hit / 2, y: 0, width: hit, height: h } : { y: v - hit / 2, x: 0, height: hit, width: w })}
                      fill="transparent"
                      style={{ touchAction: 'none', cursor: vertical ? 'ew-resize' : 'ns-resize', outline: 'none' }}
                      role="slider" tabIndex={0}
                      aria-label={`${label}, ${name}`}
                      aria-orientation={vertical ? 'horizontal' : 'vertical'}
                      aria-valuemin={Math.round(limits(lines, group, side, editor.size)[0])}
                      aria-valuemax={Math.round(limits(lines, group, side, editor.size)[1])}
                      aria-valuenow={Math.round(v)}
                      aria-valuetext={`${Math.round(v)} of ${vertical ? w : h}`}
                      data-testid={`line-${label}-${group}-${side}`}
                      onPointerDown={e => { e.preventDefault(); e.currentTarget.setPointerCapture?.(e.pointerId); setActive(idx); dragTo(idx, e) }}
                      onPointerMove={e => { if (active === idx) dragTo(idx, e) }}
                      onPointerUp={() => { setActive(null); setPos(null) }}
                      onPointerCancel={() => { setActive(null); setPos(null) }}
                      onKeyDown={e => onKey(idx, e)}
                      onFocus={() => setFocus(idx)} onBlur={() => setFocus(null)}
                    />
                    {isOn && <rect {...(vertical ? { x: v - 6 / k, y: 0, width: 12 / k, height: h } : { y: v - 6 / k, x: 0, height: 12 / k, width: w })} fill="none" stroke="#F2EEE8" strokeWidth={1 / k} pointerEvents="none" />}
                  </g>
                )
              })}
            </svg>
          )}
        </div>
        {loupeStyle && <div className="absolute rounded-[10px] border-2 border-chalk shadow-float pointer-events-none overflow-hidden" style={loupeStyle} aria-hidden="true" data-testid={`loupe-${label}`}>
          <div className="absolute inset-0" style={{ background: 'linear-gradient(#F2EEE8,#F2EEE8) center/1px 100% no-repeat, linear-gradient(#F2EEE8,#F2EEE8) center/100% 1px no-repeat', opacity: 0.55 }} />
        </div>}
      </div>

      <p className="text-xs text-chalk-soft mt-2">
        <span style={{ color: COLOR.outer }}>Green</span> lines: the card&apos;s outer edge. <span style={{ color: COLOR.inner }}>Amber</span> lines: where the printed border ends. Drag a line, or focus it and use the arrow keys (Shift for bigger steps).
      </p>

      <div className="flex flex-wrap gap-2 mt-3">
        {!measured && !confirmed && !noBorder && <button type="button" className={btn.primary} onClick={onConfirm} data-testid={`confirm-${label}`}>These lines are right</button>}
        <button type="button" className={btn.secondary} onClick={onReset} disabled={!changed && !noBorder} data-testid={`reset-${label}`}>Reset the lines</button>
        <button type="button" className={btn.secondary} aria-pressed={noBorder} onClick={() => onNoBorder(!noBorder)} data-testid={`noborder-${label}`}>
          {noBorder ? 'This card has a border' : 'No border (full-art card)'}
        </button>
      </div>
    </div>
  )
}

