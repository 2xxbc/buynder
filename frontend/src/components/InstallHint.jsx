import { useEffect, useState } from 'react'
import { HINT_KEY as KEY, dismissedRecently, isAndroid, isIOS, useStandalone } from '../standalone'

// A small "Get the app" card for phones. iPhone: the three steps (Safari can't be told to install, only shown how).
// Android: an Install button, once Chrome says the app can be installed. Never shown inside the installed app,
// on a computer, or after being dismissed.
export default function InstallHint() {
  const standalone = useStandalone()
  const [hidden, setHidden] = useState(() => dismissedRecently())
  const [prompt, setPrompt] = useState(null)
  const ios = isIOS()
  const android = isAndroid()

  useEffect(() => {
    const onPrompt = e => { e.preventDefault(); setPrompt(e) }
    const onInstalled = () => setPrompt(null)
    window.addEventListener('beforeinstallprompt', onPrompt)
    window.addEventListener('appinstalled', onInstalled)
    return () => {
      window.removeEventListener('beforeinstallprompt', onPrompt)
      window.removeEventListener('appinstalled', onInstalled)
    }
  }, [])

  const dismiss = () => {
    try { window.localStorage.setItem(KEY, String(Date.now())) } catch { /* private mode: it just comes back next visit */ }
    setHidden(true)
  }
  const install = async () => {
    const p = prompt
    setPrompt(null)
    if (p) { p.prompt(); await p.userChoice.catch(() => null) }
    dismiss()
  }

  if (standalone || hidden) return null
  if (!(ios || (android && prompt))) return null

  return (
    <aside aria-label="Get the app" data-testid="install-hint" className="md:hidden glass rounded-panel p-4 mb-6 relative">
      <button type="button" onClick={dismiss} aria-label="Dismiss, no thanks"
        className="absolute top-1 right-1 w-11 h-11 flex items-center justify-center rounded-full text-chalk-soft hover:text-chalk">
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
      </button>
      <p className="font-display font-semibold pr-10">Get the Buynder app</p>
      {ios ? (
        <>
          <p className="text-sm text-chalk-soft mt-1">Open this page in Safari, then:</p>
          <ol className="text-sm text-chalk-soft mt-2 list-decimal pl-5 space-y-1">
            <li>Tap the <strong className="text-chalk">Share</strong> button (the square with an arrow).</li>
            <li>Scroll down and tap <strong className="text-chalk">Add to Home Screen</strong>.</li>
            <li>Tap <strong className="text-chalk">Add</strong>.</li>
          </ol>
        </>
      ) : (
        <>
          <p className="text-sm text-chalk-soft mt-1">Put Buynder on your home screen. It opens full screen, like an app.</p>
          <button type="button" onClick={install} className="mt-3 inline-flex items-center justify-center rounded-full bg-chalk text-stage font-semibold px-5 py-2.5">Install</button>
        </>
      )}
    </aside>
  )
}
