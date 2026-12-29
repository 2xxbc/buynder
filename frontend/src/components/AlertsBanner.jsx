import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../AuthContext'
import { apiFetch } from '../config'

// Shown on every page when the Buynder bot couldn't DM you (the bot sets alert_settings.dm_problem; /me reports it)
export default function AlertsBanner() {
  const { user } = useAuth()
  const [state, setState] = useState('')   // '' | 'busy' | 'done' | 'error'
  const problem = user?.alerts_problem
  if (!problem || state === 'done') return null

  async function retry() {
    setState('busy')
    try {
      const res = await apiFetch('/alerts/retry-discord', { method: 'POST' })
      setState(res.ok ? 'done' : 'error')
    } catch {
      setState('error')
    }
  }

  return (
    <div role="alert" className="mb-6 rounded-panel bg-chalk/[0.06] border border-volt/40 px-5 py-4 text-sm">
      {problem === 'dms_closed' ? (
        <>
          <p className="font-semibold">We couldn't send your Discord price alerts</p>
          <p className="mt-1 text-chalk-soft">
            Discord isn't letting the Buynder bot message you. In Discord, open the Buynder server, tap its name, then
            Privacy Settings, and turn on Direct Messages. Then press the button and we'll send today's alerts again.
          </p>
          <button type="button" onClick={retry} disabled={state === 'busy'}
            className="mt-3 rounded-full bg-chalk text-stage font-semibold px-4 py-2 hover:bg-chalk/85 disabled:opacity-60 transition-colors">
            {state === 'busy' ? 'One moment…' : "I've allowed DMs, try again"}
          </button>
        </>
      ) : (
        <>
          <p className="font-semibold">We couldn't send your Discord price alerts</p>
          <p className="mt-1 text-chalk-soft">
            Discord says your account can't be reached (you may have left the Buynder server). Link it again on the{' '}
            <Link to="/alerts" className="underline underline-offset-4 hover:text-chalk">Alerts</Link> page.
          </p>
        </>
      )}
      {state === 'error' && <p className="mt-2 text-down-bright">That didn't work. Please try again.</p>}
    </div>
  )
}
