import { useState, useEffect } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { apiFetch } from '../config'
import { useAuth } from '../AuthContext'
import { acceptInvite, cleanToken } from '../friendsApi'
import { btn } from '../components/ui'

// /invite/<token>: who invited you, and what to do next (sign up, log in, or accept)
function Invite() {
  const { token: raw } = useParams()
  const token = cleanToken(raw)
  const { user, loading: authLoading } = useAuth()
  const navigate = useNavigate()
  const [info, setInfo] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!token) return
    apiFetch(`/invite/${token}`).then(r => r.json()).then(setInfo).catch(() => setInfo({ valid: false, error: "We couldn't check this link. Try again in a minute." }))
  }, [token])

  async function accept() {
    setBusy(true)
    setError('')
    const friend = await acceptInvite(token)
    setBusy(false)
    if (friend) navigate('/friends')
    else setError("That didn't work. The link may have just expired.")
  }

  const shownInfo = token ? info : { valid: false }   // a link that isn't even shaped like one needs no lookup
  if (!shownInfo || authLoading) return <p className="text-chalk-soft text-center py-24" role="status">Checking your invite…</p>

  if (!shownInfo.valid) {
    return (
      <div className="max-w-md mx-auto text-center py-16">
        <h1 className="font-display text-2xl font-semibold">This invite isn't valid</h1>
        <p className="mt-3 text-chalk-soft">{shownInfo.error || "This invite link isn't valid any more. It may have expired or been turned off."}</p>
        <p className="mt-2 text-chalk-soft">Ask your friend for a new one.</p>
        <Link to="/" className={`${btn.primary} mt-6`}>Go to Buynder</Link>
      </div>
    )
  }

  return (
    <div className="max-w-md mx-auto text-center py-16">
      <h1 className="font-display text-2xl sm:text-3xl font-semibold">{shownInfo.inviter} invited you to Buynder</h1>
      <p className="mt-3 text-chalk-soft">
        Buynder tracks Pokémon card prices and your collection. Connect with {shownInfo.inviter} to be friends here.
        You choose what your friends can see, and it starts as nothing.
      </p>
      {error && <p role="alert" className="mt-4 text-sm text-down-bright font-semibold">{error}</p>}
      {user ? (
        <button type="button" onClick={accept} disabled={busy} className={`${btn.primary} mt-6`}>
          {busy ? 'Connecting…' : `Connect with ${shownInfo.inviter}`}
        </button>
      ) : (
        <div className="mt-6 flex flex-col sm:flex-row gap-3 justify-center">
          <Link to={`/signup?invite=${token}`} className={btn.primary}>Create an account</Link>
          <Link to={`/login?invite=${token}`} className={btn.secondary}>I have an account</Link>
        </div>
      )}
    </div>
  )
}

export default Invite
