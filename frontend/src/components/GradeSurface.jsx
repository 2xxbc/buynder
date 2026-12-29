import { useId } from 'react'

// "Your own look under a lamp" (optional): tilt the card under a lamp, look at the front and the back, then say none / light / deep for scratches and for dents, and none / light / clear for creases, per side, or skip. The answer can only LOWER the surface score: "none" changes nothing, because a part we could not see well is never made clean by an
// answer. Skipping gives exactly the grade without it. Nothing is saved; the answers are sent with the numbers to /grade-adjust.
//   props: answers ({ front: { scratches, dents }, back }), onChange(next), busy, surface (the surface sub-score: score, text, source), sides (the photos we have)

const KINDS = [
  ['scratches', 'Scratches', [['none', 'None'], ['light', 'Light'], ['deep', 'Deep']], 'Fine lines you can see when you tilt the card under the lamp.'],
  ['dents', 'Dents', [['none', 'None'], ['light', 'Light'], ['deep', 'Deep']], 'Small hollows or pressed-in spots, with no fold line.'],
  ['creases', 'Creases', [['none', 'None'], ['light', 'Light: only when tilted'], ['clear', 'Clear: seen straight on']], 'A fold or bend line. A crease you see holds the whole grade down.'],
]

function Choice({ legend, hint, levels, value, onPick, disabled, testid }) {
  const id = useId()
  return (
    <fieldset className="min-w-0" data-testid={testid}>
      <legend className="text-sm mb-1">{legend}</legend>
      {hint && <p className="text-xs text-chalk-soft mb-1">{hint}</p>}
      <div className="flex flex-wrap gap-2">
        {levels.map(([v, label]) => (
          <label key={v} className={`inline-flex items-center justify-center min-h-[44px] px-4 rounded-full border text-sm font-semibold cursor-pointer transition-colors
            ${value === v ? 'bg-chalk text-stage border-chalk' : 'border-chalk/15 text-chalk hover:bg-chalk/5'} focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-chalk`}>
            <input type="radio" name={id} value={v} checked={value === v} disabled={disabled} onChange={() => onPick(v)} className="sr-only" />
            {label}
          </label>
        ))}
        <button type="button" disabled={disabled || !value} onClick={() => onPick(null)} className="min-h-[44px] px-2 text-sm underline underline-offset-4 text-chalk-soft disabled:opacity-40">Skip</button>
      </div>
    </fieldset>
  )
}

export default function GradeSurface({ answers, onChange, busy, surface, sides }) {
  const uid = useId()
  function pick(side, kind, v) {
    const next = { ...answers, [side]: { ...(answers[side] || {}) } }
    if (v === null) delete next[side][kind]; else next[side][kind] = v
    if (!Object.keys(next[side]).length) delete next[side]
    onChange(next)
  }
  const answered = Object.keys(answers).length > 0
  return (
    <section className="glass rounded-panel p-5 sm:p-6 mb-6" aria-labelledby={`${uid}-h`} data-testid="surface-question">
      <h2 id={`${uid}-h`} className="font-semibold text-lg">Your own look under a lamp (optional)</h2>
      <p className="text-sm text-chalk-soft mt-1 mb-4 max-w-2xl">
        Photos hide fine scratches and dents. Tilt the card under a lamp and look at the front and then the back. Your answer can only <strong className="text-chalk">lower</strong> the grade:
        saying "none" changes nothing, because a part we could not see well is never made clean by an answer. Skip it and nothing changes. Nothing is saved.
      </p>
      <div className="grid md:grid-cols-2 gap-6">
        {sides.map(side => (
          <div key={side} className="space-y-4">
            <h3 className="font-semibold capitalize">{side}</h3>
            {KINDS.map(([kind, label, levels, hint]) => (
              <Choice key={kind} legend={`${label} on the ${side}`} hint={hint} levels={levels} value={answers[side]?.[kind] || null} disabled={busy} testid={`surface-${side}-${kind}`}
                onPick={v => pick(side, kind, v)} />
            ))}
          </div>
        ))}
      </div>
      {surface && (
        <p className="mt-5 text-sm" data-testid="surface-source" aria-live="polite">
          {answered && surface.source
            ? <><strong>Where the surface score comes from:</strong> {surface.source.text} {surface.source.you !== null && surface.source.you !== undefined ? 'Part of this score is your own answer, not the photos.' : ''}</>
            : <span className="text-chalk-soft">The surface score comes from the photos only.</span>}
        </p>
      )}
    </section>
  )
}
