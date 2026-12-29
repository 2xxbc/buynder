import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { BROWSE_LIMIT } from '../config'

// Shown when the daily browsing limit is reached (see browse_budget.py). It stays for the page you are on.
export default function BrowseLimitNotice() {
  const { pathname } = useLocation()
  const [notice, setNotice] = useState(null)

  useEffect(() => {
    const show = e => setNotice({ ...e.detail, at: window.location.pathname })
    window.addEventListener(BROWSE_LIMIT, show)
    return () => window.removeEventListener(BROWSE_LIMIT, show)
  }, [])

  if (!notice || notice.at !== pathname) return null
  return (
    <div role="alert" className="glass rounded-panel p-4 md:p-5 mb-6" data-testid="browse-limit">
      <p className="font-semibold">{notice.error}</p>
      {notice.login && (
        <Link to="/login" className="inline-flex items-center justify-center rounded-full bg-chalk text-stage font-semibold px-5 py-2.5 mt-3">Log in</Link>
      )}
    </div>
  )
}
