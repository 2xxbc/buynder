import { Link } from 'react-router-dom'
import { btn } from './ui'

const STEPS = [
  ['Search any card', 'Type a name, a set or a number. Prices come from real recent sales, and we say so when there are too few to trust.'],
  ['Save what you own', 'Build your collection and watchlist. See what it is worth today, condition by condition.'],
  ['Watch it move', 'Open the Trending page for the week\'s biggest risers and fallers, or share your collection with a friend.'],
]

// For visitors who aren't logged in: what Buynder is, in three steps, and one clear way in
function Welcome() {
  return (
    <section aria-labelledby="welcome-heading" className="glass rounded-panel p-6 sm:p-10 my-14 text-center">
      <h2 id="welcome-heading" className="font-display text-2xl sm:text-3xl font-semibold">Know what your cards are worth</h2>
      <p className="text-chalk-soft mt-3 max-w-xl mx-auto">Free, no ads. Made for collectors who want honest prices.</p>
      <ol className="grid gap-6 sm:grid-cols-3 text-left mt-8">
        {STEPS.map(([title, body], i) => (
          <li key={title} className="rounded-[20px] bg-chalk/[0.06] p-5">
            <span className="font-display text-chalk-soft text-sm" aria-hidden="true">{i + 1}</span>
            <h3 className="font-semibold mt-1">{title}</h3>
            <p className="text-sm text-chalk-soft mt-2">{body}</p>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap justify-center gap-3 mt-8">
        <Link to="/signup" className={btn.primary}>Create a free account</Link>
        <Link to="/discovery" className={btn.secondary}>See what's trending</Link>
      </div>
    </section>
  )
}

export default Welcome
