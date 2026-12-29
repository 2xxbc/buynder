// Runs the page's assessFrame() over frames from camera_frames.py and prints where it says "full card in view".
//   node frame_check.mjs DIR    (DIR holds frames.bin / frames.json)
import fs from 'node:fs'
import { assessFrame } from '../frontend/src/components/cardInView.js'

const dir = process.argv[2]
const man = JSON.parse(fs.readFileSync(`${dir}/frames.json`))
const bin = fs.readFileSync(`${dir}/frames.bin`)
const MUST_BE_RED = new Set(['cut_top', 'cut_left', 'cut_bottom', 'cut_right', 'cut_corner', 'huge', 'none', 'closer'])
const SHOULD_BE_GREEN = new Set(['exact', 'small', 'big', 'shift', 'turn4'])
const table = {}
let falseGreen = [], missedGreen = [], n = 0
for (const m of man) {
  const grey = new Uint8Array(bin.buffer, bin.byteOffset + m.offset, m.w * m.h)
  const [x, y, w, h] = m.box
  const r = assessFrame(grey, m.w, m.h, { x, y, w, h })
  n++
  const key = `${m.shape}/${m.scene}`
  table[key] = table[key] || { green: 0, total: 0 }
  table[key].total++
  if (r.full) table[key].green++
  if (r.full && MUST_BE_RED.has(m.scene)) falseGreen.push(`${m.card} ${key}`)
  if (!r.full && SHOULD_BE_GREEN.has(m.scene)) missedGreen.push(`${m.card} ${key} (${Object.entries(r.sides).filter(([, s]) => !s.seen).map(([k, s]) => `${k}:${s.why}`).join(' ')})`)
}
for (const [k, v] of Object.entries(table)) console.log(k.padEnd(22), `${v.green}/${v.total} green`)
console.log('\nFALSE GREEN (a cut-off, too-close or empty frame):', falseGreen.length)
falseGreen.slice(0, 20).forEach(s => console.log('  ', s))
console.log('MISSED GREEN (card lined up):', missedGreen.length, 'of', man.filter(m => SHOULD_BE_GREEN.has(m.scene)).length)
missedGreen.slice(0, 40).forEach(s => console.log('  ', s))
