// "Is the whole card in view?" for the live camera. Pure functions on a small grey sample of the video (no camera, no DOM), so they can be tested alone.
// It is ADVICE ONLY: the shutter is never blocked, and a "yes" never replaces the server's own check of the photo.
//
// How it works: for each side of the outline, look for ONE straight step in brightness (card edge against the table) in a band around the outline,
// at three places along the side (not at the rounded corners). A side counts as seen only when all three places find a step of the same direction,
// on a line (they may drift a little for a slightly turned card), with nothing stronger just outside it. A card that is cut off by the frame has no edge
// there, so that side is "not seen"; a plain or low-contrast edge is "not seen" too (we say so instead of guessing). All four sides seen = full card in view.
// It cannot see a card's colour from a dark-on-dark photo, so then it says it cannot tell, and never turns green.

export const BAND = 0.09            // how far from the outline (as a share of that side's box length) an edge may sit and still count
export const MIN_STEP = 9           // the smallest brightness step (0-255) that counts as an edge
export const OUTER_RATIO = 0.7      // a step just outside the found edge this strong (against the found one) means the real edge is further out
export const TURN = 0.105           // a card turned up to about 6 degrees still counts as lined up: the three places may drift by this share of the span between them

const SEGMENTS = [[0.12, 0.3], [0.4, 0.6], [0.7, 0.88]]

// mean brightness step across one line of the side: grey is w*h, (x, y) is the line's position; dir = 'h' means the step is measured along y (a top/bottom edge)
function stepAt(grey, w, h, side, pos, a0, a1) {
  let sum = 0, n = 0
  const horizontal = side === 'top' || side === 'bottom'
  for (let t = a0; t <= a1; t++) {
    let before, after
    if (horizontal) {
      const y = Math.round(pos)
      if (y < 2 || y > h - 3 || t < 0 || t >= w) return null
      before = (grey[(y - 2) * w + t] + grey[(y - 1) * w + t]) / 2
      after = (grey[(y + 1) * w + t] + grey[(y + 2) * w + t]) / 2
    } else {
      const x = Math.round(pos)
      if (x < 2 || x > w - 3 || t < 0 || t >= h) return null
      before = (grey[t * w + x - 2] + grey[t * w + x - 1]) / 2
      after = (grey[t * w + x + 1] + grey[t * w + x + 2]) / 2
    }
    sum += after - before
    n++
  }
  return n ? sum / n : null
}

// One side: the strongest step in each of the three places and whether they agree.
function readSide(grey, w, h, box, side) {
  const horizontal = side === 'top' || side === 'bottom'
  const x0 = box.x * w, y0 = box.y * h, bw = box.w * w, bh = box.h * h
  const along0 = horizontal ? x0 : y0, alongLen = horizontal ? bw : bh
  const nominal = { top: y0, bottom: y0 + bh, left: x0, right: x0 + bw }[side]
  const dim = horizontal ? bh : bw                          // how far the band reaches is a share of the length across
  const reach = Math.max(3, Math.round(BAND * dim))
  const outer = Math.max(reach + 3, Math.round(2 * BAND * dim))
  const sign = side === 'top' || side === 'left' ? 1 : -1        // outside is towards smaller (top/left) or larger (bottom/right) positions
  const peaks = []
  for (const [s0, s1] of SEGMENTS) {
    const a0 = Math.round(along0 + s0 * alongLen), a1 = Math.round(along0 + s1 * alongLen)
    const profile = []
    for (let o = -outer; o <= outer; o++) {
      const v = stepAt(grey, w, h, side, nominal + o, a0, a1)
      profile.push(v === null ? null : { o, v })
    }
    // steps that stand out from their neighbours (a blurred edge is one wide bump: count it once)
    const peaksHere = profile.filter((p, i) => p && Math.abs(p.v) >= MIN_STEP && profile.slice(Math.max(0, i - 3), i + 4).every(q => !q || Math.abs(q.v) <= Math.abs(p.v)))
    const inBand = peaksHere.filter(p => Math.abs(p.o) <= reach)
    if (!inBand.length) return { seen: false, why: 'weak', strength: profile.reduce((m, p) => p ? Math.max(m, Math.abs(p.v)) : m, 0) }
    // the edge is the OUTERMOST strong step in the band (the card's own printed border can sit just inside it)
    const strongest = inBand.reduce((m, p) => Math.max(m, Math.abs(p.v)), 0)
    const best = inBand.filter(p => Math.abs(p.v) >= 0.5 * strongest).reduce((m, p) => (!m || p.o * -sign > m.o * -sign ? p : m), null)
    // nothing as strong further out (towards the frame's edge): else the real edge is further out and the card is too close
    const further = peaksHere.filter(p => (p.o - best.o) * -sign >= 4 && (p.o - best.o) * -sign <= outer).reduce((m, p) => Math.max(m, Math.abs(p.v)), 0)
    if (further >= OUTER_RATIO * Math.abs(best.v)) return { seen: false, why: 'too_close', strength: Math.abs(best.v) }
    peaks.push(best)
  }
  const signs = new Set(peaks.map(p => Math.sign(p.v)))
  const pos = peaks.map(p => p.o)
  const drift = Math.max(...pos) - Math.min(...pos)
  if (signs.size > 1 || drift > TURN * 0.58 * alongLen + 2) return { seen: false, why: 'not_straight', strength: Math.min(...peaks.map(p => Math.abs(p.v))) }
  return { seen: true, offset: pos[1] / dim, strength: Math.min(...peaks.map(p => Math.abs(p.v))) }
}

const TIP = {
  top: 'the top edge', bottom: 'the bottom edge', left: 'the left edge', right: 'the right edge',
}

// grey: Uint8Array w*h of the WHOLE frame; box: the outline as fractions of the frame {x, y, w, h}
// -> { full, sides: {top,left,right,bottom: {seen, why}}, tip }
export function assessFrame(grey, w, h, box) {
  const sides = {}
  for (const s of ['top', 'right', 'bottom', 'left']) sides[s] = readSide(grey, w, h, box, s)
  const missing = Object.keys(sides).filter(s => !sides[s].seen)
  if (missing.length === 0) return { full: true, sides, tip: '' }
  const closeCount = missing.filter(s => sides[s].why === 'too_close').length
  const weakCount = missing.filter(s => sides[s].why === 'weak').length
  let tip
  if (closeCount >= 2) tip = 'Move the phone back a little so the whole card is inside the outline.'
  else if (missing.length === 4 && weakCount === 4) tip = 'Put the card inside the outline, on a plain table.'
  else {
    const first = missing[0]
    const side = sides[first]
    if (side.why === 'too_close') tip = `Move back a little: ${TIP[first]} is outside the outline.`
    else if (side.why === 'weak') tip = `Cannot see ${TIP[first]} yet. Line the card up with the outline, with a plain table behind it.`
    else tip = missing.length === 1 ? `${TIP[first][0].toUpperCase()}${TIP[first].slice(1)} may be cut off. Centre the card in the outline and keep it all in the picture.` : `Line the card up with the outline: ${TIP[first]} is not in place.`
  }
  return { full: false, sides, tip }
}

// ---- sharpest frame ----

// Sharpness of a small grey sample: the average squared difference between neighbours (a blurred photo has small ones).
export function sharpness(grey, w, h) {
  let sum = 0, n = 0
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x
      const lap = 4 * grey[i] - grey[i - 1] - grey[i + 1] - grey[i - w] - grey[i + w]
      sum += lap * lap
      n++
    }
  }
  return n ? sum / n : 0
}
