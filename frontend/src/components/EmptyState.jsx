import { Link } from 'react-router-dom'
import { btn } from './ui'

// A friendly "nothing here yet" panel: what this page is for, and the one or two things to do next.
// actions: [{ to, label }] rendered as buttons (the first is the main one)
// asHeading: make the title the page's h1 (same look) for a page that has no other heading on it
function EmptyState({ title, children, actions = [], asHeading = false }) {
  const Title = asHeading ? 'h1' : 'p'
  return (
    <div className="glass rounded-panel text-center py-14 px-6">
      <Title className="font-display text-lg font-semibold">{title}</Title>
      <p className="text-sm text-chalk-soft mt-2 max-w-md mx-auto">{children}</p>
      {actions.length > 0 && (
        <div className="flex flex-wrap justify-center gap-3 mt-6">
          {actions.map((a, i) => (
            <Link key={a.to} to={a.to} className={i === 0 ? btn.primary : btn.secondary}>{a.label}</Link>
          ))}
        </div>
      )}
    </div>
  )
}

export default EmptyState
