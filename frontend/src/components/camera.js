import { sharpness } from './cardInView'
// Camera helpers for the Scanner. Plain JS (no React) so they can be tested on their own.

// Why the camera can't be used here, or null if it can.
// Browsers only allow the camera on HTTPS pages (and on localhost), so a plain-http LAN address can't use it.
export function cameraProblem() {
  if (!window.isSecureContext) return 'insecure'
  if (!navigator.mediaDevices?.getUserMedia) return 'unsupported'
  return null
}

export const PROBLEM_TEXT = {
  insecure: 'The camera only works on a secure (https) page. Open buyndermarket.com to scan with your camera, or upload a photo below.',
  unsupported: "This browser can't use a camera. Upload or take a photo instead.",
}

// Open a camera. With no deviceId, ask for the rear camera on phones (facingMode "environment");
// laptops just use their only camera. "ideal" means "prefer", so it never fails because of it.
export async function openCamera(deviceId) {
  const video = deviceId
    ? { deviceId: { exact: deviceId } }
    : { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } }
  try {
    return await navigator.mediaDevices.getUserMedia({ video, audio: false })
  } catch (err) {
    // The chosen camera vanished or can't do that size: fall back to any camera
    if (err.name === 'OverconstrainedError' || (err.name === 'NotFoundError' && deviceId)) {
      return navigator.mediaDevices.getUserMedia({ video: true, audio: false })
    }
    throw err
  }
}

// The video cameras, once permission is granted (before that, browsers hide their names).
export async function listCameras() {
  const devices = await navigator.mediaDevices.enumerateDevices()
  return devices.filter(d => d.kind === 'videoinput')
}

export function stopStream(stream) {
  stream?.getTracks().forEach(track => track.stop())
}

// A plain-language message for a getUserMedia error.
export function cameraErrorMessage(err) {
  switch (err?.name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return 'Camera access is blocked. Allow the camera for this site (the camera icon in the address bar, or your phone\'s browser settings), then try again. You can also upload a photo.'
    case 'NotFoundError':
    case 'OverconstrainedError':
      return "No camera was found. Upload or take a photo instead."
    case 'NotReadableError':
    case 'AbortError':
      return 'The camera is busy. Close other apps or tabs that use it (video calls, other scanners), then try again.'
    default:
      return "Couldn't start the camera. Upload or take a photo instead."
  }
}

// A card-shaped guide box (63:88, like a real card) for a video of this size, as fractions of the
// frame: { x, y, w, h }. As tall as 80% of the frame, unless that would be wider than 90% of it
// (a phone held upright), then as wide as 90%.
export function guideBox(videoWidth, videoHeight) {
  const CARD = 63 / 88
  let h = 0.8
  let w = (videoHeight * h * CARD) / videoWidth
  if (w > 0.9) {
    w = 0.9
    h = (videoWidth * w) / CARD / videoHeight
  }
  return { x: (1 - w) / 2, y: (1 - h) / 2, w, h }
}

// Grab the part of the current video frame inside the guide box, as a JPEG.
// box is in fractions of the frame: { x: 0.25, y: 0.15, w: 0.5, h: 0.7 }.
// Cropping to the card means the server's "top quarter = card name" step lands on the name bar.
export function captureFrame(video, box) {
  const sx = Math.round(video.videoWidth * box.x)
  const sy = Math.round(video.videoHeight * box.y)
  const sw = Math.round(video.videoWidth * box.w)
  const sh = Math.round(video.videoHeight * box.h)
  const canvas = document.createElement('canvas')
  canvas.width = sw
  canvas.height = sh
  canvas.getContext('2d').drawImage(video, sx, sy, sw, sh, 0, 0, sw, sh)
  return new Promise((resolve, reject) =>
    canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('capture failed')), 'image/jpeg', 0.92))
}

// ---- Grade check: guided camera (full-size photo, outline hint, optional advice) ----

// Ask for the rear camera at the highest size the phone offers. "ideal" never fails, it just picks the closest.
export async function openCameraHighRes() {
  const tries = [
    { facingMode: { ideal: 'environment' }, width: { ideal: 4096 }, height: { ideal: 3072 } },
    { facingMode: { ideal: 'environment' } },
    true,
  ]
  let lastErr
  for (const video of tries) {
    try { return await navigator.mediaDevices.getUserMedia({ video, audio: false }) } catch (err) {
      lastErr = err
      if (err?.name === 'NotAllowedError' || err?.name === 'SecurityError') throw err
    }
  }
  throw lastErr
}

// The WHOLE current video frame at the camera's own size (not the shrunken preview), as a JPEG.
export function captureFullFrame(video) {
  const canvas = document.createElement('canvas')
  canvas.width = video.videoWidth
  canvas.height = video.videoHeight
  canvas.getContext('2d').drawImage(video, 0, 0)
  return new Promise((resolve, reject) =>
    canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('capture failed')), 'image/jpeg', 0.92))
}

// A few frames over about a third of a second; keeps the SHARPEST one (a hand shakes, focus hunts) and returns it as a JPEG.
// Sharpness is judged on the part inside the outline, shrunk to 320 px. Only two full-size canvases exist at a time (phones have little memory).
export async function captureSharpest(video, box, { frames = 4, gapMs = 100 } = {}) {
  const vw = video.videoWidth, vh = video.videoHeight
  const sx = Math.round(vw * box.x), sy = Math.round(vh * box.y), sw = Math.round(vw * box.w), sh = Math.round(vh * box.h)
  const small = document.createElement('canvas')
  small.width = 320
  small.height = Math.max(8, Math.round((320 * sh) / sw))
  const sctx = small.getContext('2d', { willReadFrequently: true })
  let best = null, bestScore = -1
  const scores = []
  for (let i = 0; i < frames; i++) {
    if (i) await new Promise(r => setTimeout(r, gapMs))
    if (!video.videoWidth) break
    const c = document.createElement('canvas')
    c.width = vw
    c.height = vh
    c.getContext('2d').drawImage(video, 0, 0)
    sctx.drawImage(c, sx, sy, sw, sh, 0, 0, small.width, small.height)
    const px = sctx.getImageData(0, 0, small.width, small.height).data
    const grey = new Uint8Array(small.width * small.height)
    for (let k = 0; k < grey.length; k++) grey[k] = (px[k * 4] + px[k * 4 + 1] + px[k * 4 + 2]) / 3
    const score = sharpness(grey, small.width, small.height)
    scores.push(Math.round(score))
    if (score > bestScore) { best = c; bestScore = score }
  }
  if (!best) throw new Error('capture failed')
  const blob = await new Promise((resolve, reject) => best.toBlob(b => b ? resolve(b) : reject(new Error('capture failed')), 'image/jpeg', 0.92))
  return { blob, scores }
}

// The outline on screen as 4 corners (TL, TR, BR, BL), each a fraction of the whole frame: sent with the photo as a hint.
export function outlineCorners(box) {
  return [[box.x, box.y], [box.x + box.w, box.y], [box.x + box.w, box.y + box.h], [box.x, box.y + box.h]]
    .map(([x, y]) => [Math.round(x * 10000) / 10000, Math.round(y * 10000) / 10000])
}

// Live advice from a tiny grey sample of the video (96 px wide). Advice only: it never blocks the shutter.
// cur / prev are Uint8 arrays of grey values (prev may be null). Returns a short sentence or ''.
export function frameAdvice(cur, prev) {
  let sum = 0, hot = 0
  for (let i = 0; i < cur.length; i++) { sum += cur[i]; if (cur[i] >= 250) hot++ }
  const mean = sum / cur.length
  if (prev && prev.length === cur.length) {
    let diff = 0
    for (let i = 0; i < cur.length; i++) diff += Math.abs(cur[i] - prev[i])
    if (diff / cur.length > 9) return 'Hold the phone still.'
  }
  if (mean < 55) return 'It is a bit dark. Add more light.'
  if (hot / cur.length > 0.04) return 'A bright spot hides part of the card. Tilt the light, or the card, a little.'
  return ''
}

// How far the phone leans from flat, in degrees, from the deviceorientation angles (beta front-back, gamma left-right).
export function leanDegrees(beta, gamma) {
  if (typeof beta !== 'number' || typeof gamma !== 'number') return null
  return Math.round(Math.hypot(beta, gamma) * 10) / 10
}

export const LEVEL_OK_DEGREES = 4

// Plain words for how to correct a lean. beta > 0: the top of the phone is tipped up; gamma > 0: the right side is tipped down.
export function leanWords(beta, gamma) {
  const lean = leanDegrees(beta, gamma)
  if (lean === null) return ''
  if (lean <= LEVEL_OK_DEGREES) return 'Flat. Hold it there.'
  const bits = []
  if (Math.abs(beta) >= Math.abs(gamma) * 0.5) bits.push(beta > 0 ? 'lower the top' : 'lift the top')
  if (Math.abs(gamma) >= Math.abs(beta) * 0.5) bits.push(gamma > 0 ? 'lift the right side' : 'lower the right side')
  return `Leaning ${Math.round(lean)}°: ${bits.join(' and ')}.`
}

// iPhone asks for permission to read the tilt sensor; others just allow it. -> 'granted' | 'denied' | 'missing'
export async function askForTilt() {
  const D = typeof window !== 'undefined' ? window.DeviceOrientationEvent : undefined
  if (!D) return 'missing'
  if (typeof D.requestPermission === 'function') {
    try { return (await D.requestPermission()) === 'granted' ? 'granted' : 'denied' } catch { return 'denied' }
  }
  return 'granted'
}
