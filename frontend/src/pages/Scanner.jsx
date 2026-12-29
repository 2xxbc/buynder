import { useState, useRef, useEffect, useCallback } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { apiFetch } from '../config'
import CardImage from '../components/CardImage'
import SealedImage from '../components/SealedImage'
import { kindLabel } from '../components/sealedKinds'
import Modal from '../components/Modal'
import CollectionFields from '../components/CollectionFields'
import { EMPTY_ENTRY, entryBody } from '../components/collectionEntry'
import { btn, chip, field, label, money } from '../components/ui'
import GradeCheck from '../components/GradeCheck'
import {
  cameraProblem, PROBLEM_TEXT, openCamera, listCameras, stopStream,
  cameraErrorMessage, guideBox, captureFrame,
} from '../components/camera'

// Tip text color on the dark bubble above the video
const TIP_COLOR = { neutral: 'text-chalk', warn: 'text-volt', good: 'text-up-bright' }
// Until the video size is known, a box that's roughly card-shaped on a 16:9 camera
const DEFAULT_BOX = { x: 0.33, y: 0.1, w: 0.34, h: 0.8 }

function PriceScanner() {
  const problem = cameraProblem()           // 'insecure' | 'unsupported' | null, fixed for this page
  const [cameraOn, setCameraOn] = useState(false)
  const [starting, setStarting] = useState(false)
  const [cameras, setCameras] = useState([])
  const [cameraId, setCameraId] = useState('')
  const [box, setBox] = useState(DEFAULT_BOX)
  const [tip, setTip] = useState('Hold the card inside the box')
  const [tipTone, setTipTone] = useState('neutral')
  const [preview, setPreview] = useState('')
  const [scanning, setScanning] = useState(false)
  const [error, setError] = useState('')
  const [sealed, setSealed] = useState(null)   // { matches: [{ id, name, kind, price, image_url, low_data }], best } when the photo is a box
  const [result, setResult] = useState(null)   // { detected_name, matches: [{ card, pt }] }
  const [busy, setBusy] = useState(null)       // id of the card being saved or looked up
  const [saved, setSaved] = useState({})       // card id -> message shown under that card
  const [slabPrice, setSlabPrice] = useState(null)  // { state: 'loading' | 'done' | 'none', grade } for a scanned graded slab
  const [adding, setAdding] = useState(null)   // { card, pt } in the "Add to collection" form
  const [entry, setEntry] = useState(EMPTY_ENTRY)
  const [addError, setAddError] = useState('')
  const videoRef = useRef(null)
  const streamRef = useRef(null)
  const boxRef = useRef(DEFAULT_BOX)
  const tipTimer = useRef(null)
  const analyzeCanvas = useRef(null)
  const conditionRef = useRef(null)

  const stopCamera = useCallback(() => {
    stopStream(streamRef.current)
    streamRef.current = null
    clearInterval(tipTimer.current)
    tipTimer.current = null
    setCameraOn(false)
  }, [])

  // Turn the camera off when leaving the page or switching tabs/apps (saves battery, frees the camera)
  useEffect(() => {
    const onHide = () => { if (document.hidden) stopCamera() }
    document.addEventListener('visibilitychange', onHide)
    return () => {
      document.removeEventListener('visibilitychange', onHide)
      stopCamera()
    }
  }, [stopCamera])

  // Free the old preview image's memory when it's replaced
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview) }, [preview])

  // Opening the "Add to collection" form puts focus on its first field
  useEffect(() => { if (adding) conditionRef.current?.focus() }, [adding])

  // Show a stream in the <video> and fit the guide box to the camera's real size
  function attach(video, stream) {
    video.srcObject = stream
    const fit = () => {
      if (!video.videoWidth) return
      const b = guideBox(video.videoWidth, video.videoHeight)
      boxRef.current = b
      setBox(b)
    }
    video.onloadedmetadata = fit
    video.onresize = fit  // phones swap width and height when rotated
  }

  async function startCamera(deviceId) {
    setError('')
    setResult(null)
    setPreview('')
    setStarting(true)
    stopStream(streamRef.current)
    try {
      const stream = await openCamera(deviceId)
      streamRef.current = stream
      if (videoRef.current) attach(videoRef.current, stream)  // switching cameras: the video already exists
      setCameraOn(true)
      // Names of cameras are only visible after permission, so list them now
      listCameras().then(setCameras).catch(() => {})
      setCameraId(stream.getVideoTracks()[0]?.getSettings().deviceId || deviceId || '')
      clearInterval(tipTimer.current)
      tipTimer.current = setInterval(analyzeFrame, 700)
    } catch (err) {
      setCameraOn(false)
      setError(cameraErrorMessage(err))
    } finally {
      setStarting(false)
    }
  }

  // The <video> only exists once cameraOn is true, so attach the stream after it renders
  useEffect(() => {
    const video = videoRef.current
    if (cameraOn && video && streamRef.current && video.srcObject !== streamRef.current) {
      attach(video, streamRef.current)
    }
  }, [cameraOn])

  // Light/blur hints from a small copy of what's inside the box
  function analyzeFrame() {
    const video = videoRef.current
    const canvas = analyzeCanvas.current
    if (!video || !canvas || video.videoWidth === 0) return
    const b = boxRef.current
    canvas.width = 100
    canvas.height = 140
    const ctx = canvas.getContext('2d', { willReadFrequently: true })
    ctx.drawImage(video, video.videoWidth * b.x, video.videoHeight * b.y,
      video.videoWidth * b.w, video.videoHeight * b.h, 0, 0, 100, 140)
    const data = ctx.getImageData(0, 0, 100, 140).data

    let total = 0
    let edges = 0
    let prev = 0
    for (let i = 0; i < data.length; i += 4) {
      const brightness = (data[i] + data[i + 1] + data[i + 2]) / 3
      total += brightness
      if (i > 0 && Math.abs(brightness - prev) > 30) edges++
      prev = brightness
    }
    const avg = total / (data.length / 4)
    const sharpness = edges / (data.length / 4)

    if (avg < 60) { setTip('Too dark. Add more light'); setTipTone('warn') }
    else if (avg > 220) { setTip('Too bright. Reduce glare'); setTipTone('warn') }
    else if (sharpness < 0.05) { setTip('Looks blurry. Hold steady or move closer'); setTipTone('warn') }
    else if (sharpness > 0.4) { setTip('Too busy. Use a plain background'); setTipTone('warn') }
    else { setTip('Looks good. Snap when ready'); setTipTone('good') }
  }

  async function snapPhoto() {
    const video = videoRef.current
    if (!video || video.videoWidth === 0) return
    try {
      const blob = await captureFrame(video, boxRef.current)
      stopCamera()
      scan(new File([blob], 'scan.jpg', { type: 'image/jpeg' }))
    } catch {
      setError("Couldn't take the photo. Please try again.")
    }
  }

  // /scan-card reads the name (and number) off the photo and returns matching cards from our PokeTrace data.
  async function scan(file) {
    if (!file) return
    setPreview(URL.createObjectURL(file))
    setScanning(true)
    setError('')
    setResult(null)
    setSealed(null)
    setSaved({})
    try {
      const form = new FormData()
      form.append('image', file)
      const data = await (await apiFetch('/scan-card', { method: 'POST', body: form })).json()
      if (data.error) { setError(data.error); return }
      if (data.sealed?.matches?.length) { setSealed(data.sealed); return }   // a box, not a card

      // The server already searched our PokeTrace data, so every match can be saved as is
      setResult({
        detected_name: data.detected_name,
        detected_number: data.detected_number,
        slab: data.slab || null,
        best: data.best_match || null,
        how: data.how || 'text',
        confident: data.confident !== false,
        unsure: data.unsure === true,
        scan_id: data.scan_id || null,         // the history row for this scan: passed back when a card is added or watched
        scan_owner: data.scan_owner === true,
        matches: (data.matches || []).map(pt => ({
          card: { id: pt.poketrace_id, name: pt.name, number: pt.number, set: { name: pt.set_name } }, pt,
        })),
      })
    } catch {
      setError("The scan didn't go through. Check your connection and try again.")
    } finally {
      setScanning(false)
    }
  }

  // A graded slab: the price people want is that grade's price, so look it up for the best-looking card (the same
  // /card-prices call the card page makes) and show it at the top instead of making them open the card first.
  const slabKey = result?.slab?.grade_key || null
  const slabCardId = (result?.matches.find(m => m.card.id === result.best) || result?.matches[0])?.card.id || null
  const slabWanted = slabKey && slabCardId ? `${slabCardId}|${slabKey}` : null
  useEffect(() => {
    if (!slabWanted) return
    let cancelled = false
    apiFetch(`/card-prices/${encodeURIComponent(slabCardId)}`)
      .then(res => res.json())
      .then(data => {
        if (cancelled) return
        const g = (data?.graded || []).find(x => x.key === slabKey)
        setSlabPrice(g ? { at: slabWanted, state: 'done', ...g } : { at: slabWanted, state: 'none' })
      })
      .catch(() => { if (!cancelled) setSlabPrice({ at: slabWanted, state: 'none' }) })
    return () => { cancelled = true }
  }, [slabWanted, slabKey, slabCardId])
  const slabNow = slabWanted ? (slabPrice?.at === slabWanted ? slabPrice : { state: 'loading' }) : null

  // Same save as everywhere else: /save-card-poketrace puts the card on your watchlist
  async function addToWatchlist(card, pt) {
    setBusy(card.id)
    try {
      const res = await (await apiFetch(`/save-card-poketrace/${encodeURIComponent(pt.poketrace_id)}${result?.scan_id ? `?scan=${result.scan_id}` : ''}`, { method: 'POST' })).json()
      setSaved(s => ({
        ...s,
        [card.id]: res.success
          ? (res.already_existed ? 'Already on your watchlist' : 'Added to your watchlist')
          : (res.error || 'Could not add this card. Please try again.'),
      }))
    } catch {
      setSaved(s => ({ ...s, [card.id]: 'Could not add this card. Please try again.' }))
    } finally {
      setBusy(null)
    }
  }

  function openAdd(card, pt) {
    setAdding({ card, pt })
    setEntry(e => ({ ...EMPTY_ENTRY, condition: e.condition }))
    setAddError('')
  }

  // The two steps every "add to collection" uses: save the card (watchlist=0, so it stays off the
  // watchlist), then add it to the collection with the product id that step returns
  async function addToCollection(e) {
    e.preventDefault()
    if (!adding || busy) return
    const { card, pt } = adding
    setBusy(card.id)
    setAddError('')
    try {
      const saved = await (await apiFetch(`/save-card-poketrace/${encodeURIComponent(pt.poketrace_id)}?watchlist=0`, { method: 'POST' })).json()
      if (!saved.product_id) throw new Error(saved.error || 'Could not save this card.')
      const data = await (await apiFetch(`/add-to-collection/${saved.product_id}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: entryBody(entry, result?.scan_id ? { scan_id: result.scan_id } : {}),
      })).json()
      if (!data.success) throw new Error(data.error || 'Could not add this card.')
      setSaved(s => ({ ...s, [card.id]: 'Added to your collection' }))
      setAdding(null)
    } catch (err) {
      setAddError(err.message || 'Could not add this card.')
    } finally {
      setBusy(null)
    }
  }

  const pct = n => `${(n * 100).toFixed(2)}%`

  return (
    <>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Scan a card</h1>
      <p className="text-chalk-soft mt-2 mb-6 max-w-2xl">
        Point your camera at a card, or upload a photo. Flat, centered and well lit works best.
      </p>

      <section className="glass rounded-panel p-5 sm:p-6 mb-8">
        {problem && (
          <p className="rounded-[14px] bg-chalk/[0.06] border border-stage-line px-4 py-3 text-sm mb-4" role="note">{PROBLEM_TEXT[problem]}</p>
        )}

        {!cameraOn && (
          <div className="flex flex-col sm:flex-row gap-3">
            {!problem && (
              <button type="button" onClick={() => startCamera(cameraId)} disabled={starting}
                className={`${btn.primary} flex-1 py-3.5 disabled:opacity-60 disabled:cursor-wait`}>
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5" aria-hidden="true">
                  <path d="M23 7l-7 5 7 5V7z" /><rect x="1" y="5" width="15" height="14" rx="2" />
                </svg>
                {starting ? 'Starting camera…' : 'Use camera'}
              </button>
            )}
            {/* The file input stays focusable (sr-only, not hidden) so keyboard users can reach it.
                On phones it offers "take photo" too, which works even on http. */}
            <label className={`${problem ? btn.primary : btn.secondary} flex-1 py-3.5 cursor-pointer focus-within:outline-2 focus-within:outline-offset-[3px] focus-within:outline-chalk`}>
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5" aria-hidden="true">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><path d="M17 8l-5-5-5 5" /><path d="M12 3v12" />
              </svg>
              Upload or take a photo
              <input type="file" accept="image/*" className="sr-only"
                onChange={e => { scan(e.target.files[0]); e.target.value = '' }} />
            </label>
          </div>
        )}

        {cameraOn && (
          <div>
            {cameras.length > 1 && (
              <div className="mb-4 max-w-sm">
                <label htmlFor="camera-select" className={label}>Camera</label>
                <select id="camera-select" value={cameraId} onChange={e => startCamera(e.target.value)} className={field}>
                  {cameras.map((cam, i) => (
                    <option key={cam.deviceId} value={cam.deviceId}>{cam.label || `Camera ${i + 1}`}</option>
                  ))}
                </select>
              </div>
            )}

            <div className="relative max-w-2xl overflow-hidden rounded-[20px] bg-stage border border-stage-line">
              <video ref={videoRef} autoPlay playsInline muted className="w-full block" aria-label="Camera preview" />
              {/* Card-shaped guide box; the shadow darkens everything outside it */}
              <div
                className="absolute pointer-events-none border-2 border-volt/90 rounded-[14px] shadow-[0_0_0_9999px_rgb(27_23_25/0.55)]"
                style={{ left: pct(box.x), top: pct(box.y), width: pct(box.w), height: pct(box.h) }}
              />
              {/* At the bottom: the card's name is at the top of the box and must stay visible */}
              <div className="absolute bottom-3 left-1/2 -translate-x-1/2 max-w-[90%] bg-stage/90 border border-stage-line px-4 py-2 rounded-full">
                <p aria-live="polite" className={`text-sm font-semibold text-center ${TIP_COLOR[tipTone]}`}>{tip}</p>
              </div>
            </div>

            <div className="flex gap-3 mt-4 max-w-2xl">
              <button type="button" onClick={snapPhoto} className={`${btn.primary} flex-1`}>Snap photo</button>
              <button type="button" onClick={stopCamera} className={`${btn.secondary} flex-1`}>Cancel</button>
            </div>

            <div className="mt-5 text-sm text-chalk-soft">
              <p className="font-semibold text-chalk mb-1">Tips for best results</p>
              <ul className="list-disc pl-5 space-y-1">
                <li>Fill the box with the card, name at the top</li>
                <li>Place it on a plain surface that differs in colour from the card’s border, with even light and no flash</li>
                <li>Holo cards may not scan well, so try matte cards first</li>
              </ul>
            </div>
          </div>
        )}
      </section>

      <canvas ref={analyzeCanvas} className="hidden" />

      {preview && !cameraOn && (
        <section className="glass rounded-panel p-5 sm:p-6 mb-8">
          <h2 className="font-semibold mb-3">Your photo</h2>
          {/* The user's own photo (any shape), so a plain img rather than CardImage */}
          <img src={preview} alt="The photo you scanned" className="max-w-full sm:max-w-sm max-h-96 rounded-[14px]" />
        </section>
      )}

      {scanning && (
        <div className="glass rounded-panel p-6 mb-8 text-center" role="status">
          <p className="text-chalk-soft">Reading the card…</p>
        </div>
      )}

      {error && (
        <div className="rounded-panel bg-chalk/[0.06] border border-down-bright/30 p-5 sm:p-6 mb-8" role="alert">
          <p className="font-semibold text-down-bright">That didn't work</p>
          <p className="text-sm text-chalk mt-1">{error}</p>
        </div>
      )}

      {sealed && (
        <section className="glass rounded-panel p-5 sm:p-6 mb-6" aria-label="Sealed product matches">
          <p className="font-semibold">{sealed.best ? 'This looks like a sealed product' : 'This looks like a sealed product. Which one is yours?'}</p>
          <ul className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-3">
            {sealed.matches.map(m => (
              <li key={m.id}>
                <Link to={`/sealed/${m.id}`} className="glass rounded-[20px] p-3 flex gap-3 items-center hover:bg-chalk/10">
                  <SealedImage src={m.image_url} alt={m.name} className="w-20" />
                  <span className="min-w-0">
                    {sealed.best === m.id && <span className="block text-xs font-semibold text-up-bright">Best match</span>}
                    <span className="block font-semibold break-words">{m.name}</span>
                    <span className="block text-sm text-chalk-soft">{kindLabel(m.kind)}</span>
                    <span className="block text-sm tabular-nums">{m.price != null ? <>{money(m.price)}{m.low_data ? <span className="text-chalk-soft">, few sales</span> : null}</> : <span className="text-chalk-soft">No price yet</span>}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          <p className="text-sm text-chalk-soft mt-3">Matched by picture. Open one to see its price history and add it to your collection.</p>
        </section>
      )}

      {result && (
        <>
          <section className="glass rounded-panel p-5 sm:p-6 mb-6">
            {result.detected_name ? (
              <>
                <p className="text-sm text-chalk-soft">We read</p>
                <p className="font-display text-2xl font-semibold mt-1 break-words">{result.detected_name}</p>
              </>
            ) : (
              <p className="font-semibold">{result.how === 'image' ? 'Matched by picture' : 'Here is what I found'}</p>
            )}
            {!result.slab && (result.how === 'image' ? result.unsure : !result.confident) && (
              <p className="text-sm text-chalk mt-2" role="status">
                I'm not sure about this one: more than one card looks close. Check the cards below, or search by name instead.
              </p>
            )}
            {result.slab?.grade_key && slabNow && (
              <div className="mt-3 rounded-[14px] bg-chalk/[0.06] p-4" role="status">
                <p className="text-sm text-chalk-soft">{result.slab.company} {result.slab.grade} price</p>
                {slabNow.state === 'loading' && <p className="text-chalk-soft">Looking up the price…</p>}
                {slabNow.state === 'done' && (slabNow.price != null
                  ? <p className="font-display text-3xl font-semibold tabular-nums">{money(slabNow.price)}</p>
                  : <p className="text-chalk">No {result.slab.company} {result.slab.grade} sale in the last 30 days{slabNow.last_price != null ? <> (last sold {money(slabNow.last_price)})</> : null}.</p>)}
                {slabNow.state === 'done' && slabNow.price != null && (
                  <p className="text-xs text-chalk-soft mt-1">eBay sales of graded copies{slabNow.status === 'low' ? ', low data, treat it as a rough guide' : ''}, for the first card below</p>
                )}
                {slabNow.state === 'none' && <p className="text-chalk">No {result.slab.company} {result.slab.grade} price for this card yet. Open it below to see every grade.</p>}
              </div>
            )}
            {result.slab && (
              <p className="text-sm text-chalk mt-2" role="status">
                {result.slab.grade_key
                  ? <>Graded slab: <strong>{result.slab.company} {result.slab.grade}</strong> (read from the label){result.slab.cert ? <>, cert {result.slab.cert}</> : null}. Pick the right card below to see its {result.slab.company} {result.slab.grade} price.</>
                  : <>This looks like a graded slab, but I couldn't read the grade with confidence{result.slab.company ? ` (${result.slab.company})` : ''}. Pick the card below, then choose the grade on its page.</>}
              </p>
            )}
          </section>

          {result.scan_owner && <p className="text-sm text-chalk-soft mb-2"><Link to="/scan-history" className="underline underline-offset-2">Recent scans</Link></p>}
          <h2 className="font-display text-xl font-semibold mb-1">{result.best || result.matches.length < 2 ? 'Matches' : 'Which one is yours?'}</h2>
          {result.matches.some(m => m.pt?.match_score != null) && (
            <p className="text-sm text-chalk-soft mb-4">
              {result.how === 'image' ? "I couldn't read the card's text, so I compared your photo with card pictures. " : 'I also compared your photo with each card\'s picture. '}
              {result.best ? 'One card is a clear match.' : 'No single card clearly wins, so pick yours.'}
            </p>
          )}

          {result.matches.length === 0 ? (
            <p className="text-chalk-soft">No cards found with that name. Try a clearer photo, or <Link to="/" className="underline underline-offset-2">search by name instead</Link>.</p>
          ) : (
            <ul className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3 sm:gap-4">
              {result.matches.map(({ card, pt }) => (
                <li key={card.id} className="glass rounded-[20px] p-3 sm:p-4 flex flex-col">
                  <CardImage src={pt?.image} alt={card.name} className="w-full mb-3" />
                  {result.best === card.id && <p className="text-xs font-semibold text-up-bright mb-1">Best match</p>}
                  <p className="font-semibold truncate">{card.name}</p>
                  <p className="text-sm text-chalk-soft truncate">{card.set?.name}{card.number ? ` #${card.number}` : ''}</p>
                  {pt?.match_score != null && <p className="text-xs text-chalk-soft">{pt.match_score}% like your photo</p>}
                  <div className="mt-auto pt-3 flex flex-col gap-2">
                    {pt ? (
                      <>
                        <button type="button" onClick={() => openAdd(card, pt)} disabled={busy !== null}
                          className="w-full rounded-full bg-chalk text-stage text-sm font-semibold py-2 hover:bg-chalk/85 transition-colors disabled:opacity-60 disabled:cursor-wait">
                          Add to collection
                        </button>
                        <button type="button" onClick={() => addToWatchlist(card, pt)} disabled={busy !== null}
                          className="w-full rounded-full border border-chalk/25 text-sm font-semibold py-2 hover:bg-chalk/10 transition-colors disabled:opacity-60 disabled:cursor-wait">
                          {busy === card.id && !adding ? 'Adding…' : 'Add to watchlist'}
                        </button>
                        <Link to={`/card/${pt.poketrace_id}${result.slab?.grade_key ? `?grade=${result.slab.grade_key}` : ''}`} className="text-center text-xs text-chalk-soft underline underline-offset-2 hover:text-chalk">
                          {result.slab?.grade_key ? `${result.slab.company} ${result.slab.grade} price and sales` : 'Prices and sales'}
                        </Link>
                      </>
                    ) : null}
                    {saved[card.id] && <p className="text-xs text-chalk-soft" role="status">{saved[card.id]}</p>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {adding && (
        <Modal title="Add to collection" subtitle={`${adding.card.name}${adding.card.number ? ` #${adding.card.number}` : ''}, ${adding.card.set?.name || ''}`}
          onClose={() => setAdding(null)}>
          <form onSubmit={addToCollection}>
            <CollectionFields entry={entry} setEntry={setEntry} firstFieldRef={conditionRef} />
            {addError && <p className="text-sm text-down-bright mt-3" role="alert">{addError}</p>}
            <div className="flex gap-3 mt-5">
              <button type="submit" disabled={busy !== null} className={`${btn.primary} flex-1 disabled:opacity-60 disabled:cursor-wait`}>
                {busy ? 'Adding…' : 'Add'}
              </button>
              <button type="button" onClick={() => setAdding(null)} className={`${btn.secondary} flex-1`}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  )
}

// The scanner opens with a choice: the price scan (everything above, unchanged) or the grade check.
// The choice is in the address (?mode=grade) so the back button and bookmarks keep it.
function Scanner() {
  const [params, setParams] = useSearchParams()
  const mode = params.get('mode') === 'grade' ? 'grade' : 'price'
  const choose = m => setParams(m === 'grade' ? { mode: 'grade' } : {}, { replace: true })
  return (
    <>
      <div role="radiogroup" aria-label="What do you want to do?" className="inline-flex rounded-full border border-chalk/15 p-1 mb-6">
        {[['price', 'Price'], ['grade', 'Grade check']].map(([value, text]) => (
          <button key={value} type="button" role="radio" aria-checked={mode === value} onClick={() => choose(value)}
            className={`${chip(mode === value)} px-4 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-chalk`}>
            {text}
          </button>
        ))}
      </div>
      {mode === 'grade' ? <GradeCheck /> : <PriceScanner />}
    </>
  )
}

export default Scanner
