// Centering lines: the maths behind the draggable lines in Grade check (no React here, so it is easy to test).
// A card has 8 lines: for each side the card's OUTER edge and the INNER edge of its printed border.
// Positions are px of the straightened picture the server sent (the card plus a little table round it).
// The server checks the same rules again (grade_combine.centering_from_lines) and recomputes the grade.

export const GAP = 2                 // px: two lines of one side can not touch or cross
export const SIDES = ['left', 'top', 'right', 'bottom']
export const GUESS_SHARE = 0.045     // where the inner lines start when the border could not be measured (a labelled guess)

// The 8 lines, in the order the keyboard moves between them: [group, side, label]
export const LINES = [
  ['outer', 'left', 'outer left edge'], ['inner', 'left', 'inner left border edge'],
  ['inner', 'right', 'inner right border edge'], ['outer', 'right', 'outer right edge'],
  ['outer', 'top', 'outer top edge'], ['inner', 'top', 'inner top border edge'],
  ['inner', 'bottom', 'inner bottom border edge'], ['outer', 'bottom', 'outer bottom edge'],
]

export const isVertical = side => side === 'left' || side === 'right'

export function startLines(editor) {
  const o = { ...editor.outer }
  const cw = o.right - o.left, ch = o.bottom - o.top
  const guess = {
    left: o.left + cw * GUESS_SHARE, right: o.right - cw * GUESS_SHARE,
    top: o.top + ch * GUESS_SHARE * 0.7, bottom: o.bottom - ch * GUESS_SHARE * 0.7,
  }
  const inner = {}
  for (const s of SIDES) inner[s] = editor.inner?.[s] == null ? guess[s] : editor.inner[s]
  return { outer: o, inner }
}

// the allowed range of one line, given the others
export function limits(lines, group, side, size) {
  const [w, h] = size
  const { outer: o, inner: i } = lines
  switch (`${group}.${side}`) {
    case 'outer.left': return [0, i.left - GAP]
    case 'inner.left': return [o.left + GAP, i.right - GAP]
    case 'inner.right': return [i.left + GAP, o.right - GAP]
    case 'outer.right': return [i.right + GAP, w]
    case 'outer.top': return [0, i.top - GAP]
    case 'inner.top': return [o.top + GAP, i.bottom - GAP]
    case 'inner.bottom': return [i.top + GAP, o.bottom - GAP]
    default: return [i.bottom + GAP, h]
  }
}

// move one line (clamped: it cannot cross another line or leave the picture)
export function moveLine(lines, group, side, value, size) {
  if (!Number.isFinite(value)) return lines
  const [lo, hi] = limits(lines, group, side, size)
  const v = Math.min(hi, Math.max(lo, value))
  return { ...lines, [group]: { ...lines[group], [side]: v } }
}

// left/right and top/bottom shares in whole percent (the same rounding as the server), or null when a border is empty
export function shares(lines) {
  const { outer: o, inner: i } = lines
  const pair = (a, b) => (a + b > 0 ? [Math.round(100 * a / (a + b)), Math.round(100 * b / (a + b))] : null)
  return {
    lr: pair(i.left - o.left, o.right - i.right),
    tb: pair(i.top - o.top, o.bottom - i.bottom),
  }
}

// the score for the more off-centre side, with the same step table the server uses: [[limit, score], ...] (bigger share <= limit -> score)
export function scoreFor(share, steps, floor = 2) {
  if (!share) return null
  const worst = Math.max(...share)
  for (const [limit, score] of steps) if (worst <= limit) return score
  return floor                       // past the last step (front 2, back 3: the same floors as grade_combine.py)
}

export function liveScore(lines, steps, floor = 2) {
  const s = shares(lines)
  const parts = [scoreFor(s.lr, steps, floor), scoreFor(s.tb, steps, floor)].filter(v => v != null)
  return parts.length ? Math.min(...parts) : null
}

// a plain JSON copy of the lines for the server
export function toServer(lines) {
  const r = v => Math.round(v * 10) / 10
  const pick = g => Object.fromEntries(SIDES.map(s => [s, r(g[s])]))
  return { outer: pick(lines.outer), inner: pick(lines.inner) }
}

export function sameLines(a, b) {
  return SIDES.every(s => Math.abs(a.outer[s] - b.outer[s]) < 0.05 && Math.abs(a.inner[s] - b.inner[s]) < 0.05)
}
