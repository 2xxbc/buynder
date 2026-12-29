import { useEffect, useState } from 'react'

// true while the screen matches a CSS media query, and it follows when the window is resized or the phone is turned.
// (Used to draw only the layout that is showing, instead of drawing both and hiding one with CSS.)
export default function useMediaQuery(query) {
  const get = () => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(query).matches : false)
  const [matches, setMatches] = useState(get)
  useEffect(() => {
    if (!window.matchMedia) return undefined
    const mq = window.matchMedia(query)
    const on = () => setMatches(mq.matches)
    on()
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [query])
  return matches
}
