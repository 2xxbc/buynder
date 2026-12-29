import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { apiFetch } from '../config'
import { btn } from '../components/ui'

// The unsubscribe link in alert emails. A button (not an automatic change on load), so mail scanners that open
// links can't unsubscribe anyone. Mail apps' own "Unsubscribe" buttons POST to the API directly (one-click).
function Unsubscribe() {
  const { token } = useParams()
  const [state, setState] = useState('ask')   // ask | busy | done | bad
  const [delivery, setDelivery] = useState('')

  async function confirm() {
    setState('busy')
    try {
      const res = await apiFetch(`/alerts/unsubscribe/${encodeURIComponent(token)}`, { method: 'POST' })
      const d = await res.json()
      if (res.ok && d.success) { setDelivery(d.delivery); setState('done') } else setState('bad')
    } catch {
      setState('bad')
    }
  }

  return (
    <div className="max-w-lg mx-auto text-center glass rounded-panel px-6 py-12 sm:p-14 my-6 sm:my-12">
      {state === 'done' ? (
        <>
          <h1 className="font-display text-2xl sm:text-3xl font-semibold">You're unsubscribed</h1>
          <p className="text-chalk-soft mt-3">
            No more alert emails. {delivery === 'discord' ? 'Your Discord alerts keep coming.' : ''} You can change this any time on the Alerts page.
          </p>
          <Link to="/alerts" className={`${btn.secondary} mt-7`}>Alerts</Link>
        </>
      ) : state === 'bad' ? (
        <>
          <h1 className="font-display text-2xl sm:text-3xl font-semibold">This link doesn't work</h1>
          <p className="text-chalk-soft mt-3">It may be old or cut off. Log in and turn email alerts off on the Alerts page instead.</p>
          <Link to="/alerts" className={`${btn.secondary} mt-7`}>Alerts</Link>
        </>
      ) : (
        <>
          <h1 className="font-display text-2xl sm:text-3xl font-semibold">Stop alert emails?</h1>
          <p className="text-chalk-soft mt-3">You'll stop getting Buynder price alert emails. Discord alerts, if you have them, aren't affected.</p>
          <button type="button" onClick={confirm} disabled={state === 'busy'} className={`${btn.primary} mt-7`}>
            {state === 'busy' ? 'One moment…' : 'Unsubscribe'}
          </button>
        </>
      )}
    </div>
  )
}

export default Unsubscribe
