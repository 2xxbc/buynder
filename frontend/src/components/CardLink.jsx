import { Link } from 'react-router-dom'

const FOCUS = 'rounded-chip focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-chalk'

// A link to the full card page (/card/<PokeTrace id>). With no id it is plain text, never a dead link.
// `picture` links are skipped by Tab and hidden from screen readers, so each card has one tab stop (its name).
export default function CardLink({ id, picture = false, className = '', children }) {
  if (!id) return <span className={className}>{children}</span>
  const extra = picture ? { tabIndex: -1, 'aria-hidden': 'true' } : {}
  return <Link to={`/card/${encodeURIComponent(id)}`} className={`${FOCUS} ${picture ? 'block' : 'hover:underline underline-offset-2'} ${className}`} {...extra}>{children}</Link>
}
