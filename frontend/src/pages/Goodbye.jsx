import { Link } from 'react-router-dom'
import { btn } from '../components/ui'

// Shown right after an account is deleted
function Goodbye() {
  return (
    <div className="max-w-lg mx-auto text-center glass rounded-panel px-6 py-12 sm:p-14 my-6 sm:my-12">
      <h1 className="font-display text-2xl sm:text-3xl font-semibold">Your account is deleted</h1>
      <p className="text-chalk-soft mt-3">
        Your cards, trades and share links are gone, and you're logged out. Thanks for using Buynder.
      </p>
      <div className="flex flex-wrap gap-3 justify-center mt-7">
        <Link to="/" className={btn.primary}>Go to Market</Link>
      </div>
    </div>
  )
}

export default Goodbye
