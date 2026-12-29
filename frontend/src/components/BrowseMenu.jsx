import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import useDismiss from './useDismiss'
import { BROWSE_LINKS, isBrowsePath } from './browseLinks'

// The one "Browse" menu that holds Sets, the Weekly article and Sealed products. On the phone it opens above the
// floating pill (variant "pill"), on mid-size screens it drops down from the top bar (variant "bar"). On wide
// screens the top bar shows Sets and Weekly directly instead.
export default function BrowseMenu({ variant, icon, idle, active, focus = '' }) {
  const { pathname } = useLocation()
  const [open, setOpen] = useState(false)
  const ref = useDismiss(open, () => setOpen(false))
  const here = isBrowsePath(pathname)
  const panel = variant === 'pill'
    ? 'absolute bottom-full mb-3 left-0 w-60'   // anchored to the pill (it is position: relative), so it never leaves the screen
    : 'absolute top-full mt-2 right-0 w-64'

  return (
    <div ref={ref} className={variant === 'pill' ? '' : 'relative'}>
      <button type="button" aria-expanded={open} aria-haspopup="true" onClick={() => setOpen(o => !o)}
        aria-current={here ? 'page' : undefined}
        className={variant === 'pill'
          ? `flex flex-col items-center justify-center gap-0.5 w-[3.75rem] h-12 rounded-full text-[10px] font-semibold transition-colors focus-visible:outline-offset-1 ${focus} ${here || open ? active : idle}`
          : `px-4 py-2 rounded-full text-sm font-semibold transition-colors ${here || open ? active : idle}`}>
        {variant === 'pill' ? <>{icon}Browse</> : <>Browse <span aria-hidden="true">▾</span></>}
      </button>
      {open && (
        <ul role="menu" aria-label="Browse" data-testid="browse-menu"
          className={`${panel} z-50 glass rounded-panel shadow-float p-2 text-chalk`}>
          {BROWSE_LINKS.map(l => (
            <li key={l.to} role="none">
              <Link to={l.to} role="menuitem" onClick={() => setOpen(false)}
                className={`block rounded-[1.1rem] px-4 py-2.5 hover:bg-chalk/10 ${pathname === l.to || pathname.startsWith(l.to + '/') ? 'bg-chalk/10' : ''}`}>
                <span className="block font-semibold text-sm">{l.label}</span>
                <span className="block text-xs text-chalk-soft">{l.note}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
