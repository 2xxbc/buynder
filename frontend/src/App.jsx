import { useEffect, useState } from 'react'
import { BrowserRouter, Routes, Route, Link, NavLink, Navigate, useLocation, useNavigate, useNavigationType } from 'react-router-dom'
import { AuthProvider, useAuth } from './AuthContext'
import { TRENDING } from './names'
import { apiFetch } from './config'
import { OFFERS_CHANGED } from './components/FriendOffers'
import { useFriendRequestCount } from './components/useFriendRequests'
import CountBadge from './components/CountBadge'
import BrowseLimitNotice from './components/BrowseLimitNotice'
import Market from './pages/Market'
import CardDetail from './pages/CardDetail'
import Discovery from './pages/Discovery'
import Collection from './pages/Collection'
import Sold from './pages/Sold'
import Portfolio from './pages/Portfolio'
import Scanner from './pages/Scanner'
import Watchlist from './pages/Watchlist'
import Trades from './pages/Trades'
import Login from './pages/Login'
import Signup from './pages/Signup'
import ForgotPassword from './pages/ForgotPassword'
import ResetPassword from './pages/ResetPassword'
import ConfirmEmail from './pages/ConfirmEmail'
import SharedView from './pages/SharedView'
import Sealed from './pages/Sealed'
import SealedProduct from './pages/SealedProduct'
import Sets from './pages/Sets'
import SetPage from './pages/SetPage'
import SharedWithMe from './pages/SharedWithMe'
import Alerts from './pages/Alerts'
import Unsubscribe from './pages/Unsubscribe'
import AlertsBanner from './components/AlertsBanner'
import LockedFeature from './components/LockedFeature'
import Footer from './components/Footer'
import NotFound from './pages/NotFound'
import Privacy from './pages/Privacy'
import Terms from './pages/Terms'
import Settings from './pages/Settings'
import ScanHistory from './pages/ScanHistory'
import Friends from './pages/Friends'
import FriendView from './pages/FriendView'
import Invite from './pages/Invite'
import Goodbye from './pages/Goodbye'
import InstallHint from './components/InstallHint'
import BrowseMenu from './components/BrowseMenu'
import Weekly from './pages/Weekly'
import { useStandalone } from './standalone'

// The "My cards" group — one link in the nav, tabs inside
const MY_CARDS = [
  { to: '/portfolio', label: 'Portfolio' },
  { to: '/collection', label: 'Collection' },
  { to: '/watchlist', label: 'Watchlist' },
  { to: '/sold', label: 'Sold' },
  { to: '/trades', label: 'Trades' },
  { to: '/shared-with-me', label: 'Shared' },
  { to: '/friends', label: 'Friends' },
]
const ALERTS_TAB = { to: '/alerts', label: 'Alerts' }   // shown only while the server's alerts switch is on
const isMyCards = path => [...MY_CARDS, ALERTS_TAB].some(l => path.startsWith(l.to))

// Classes for the header and phone nav (one dark theme since 2026-10-25)
const THEME = {
    bar: 'bg-stage/70 border-stage-line',
    idle: 'text-chalk-soft hover:text-chalk hover:bg-chalk/10',
    active: 'text-chalk bg-chalk/10',
    primary: 'bg-volt hover:bg-volt-deep text-stage',
    secondary: 'border border-stage-line text-chalk hover:bg-chalk/10',
    muted: 'text-chalk-soft',
    pill: 'bg-chalk text-stage',
    pillIdle: 'text-stage/60 hover:text-stage',
    pillActive: 'bg-stage text-chalk',
    pillFocus: 'focus-visible:outline-stage',
}

// ── Small line icons for the phone nav ──
const Icon = ({ children }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
    strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5" aria-hidden="true">
    {children}
  </svg>
)
const IconMarket = () => <Icon><path d="M3 10.5 12 3l9 7.5" /><path d="M5 9.5V21h14V9.5" /></Icon>
const IconMovers = () => <Icon><path d="M3 17l6-6 4 4 8-8" /><path d="M15 7h6v6" /></Icon>
const IconScan = () => <Icon><path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3" /><rect x="9" y="8" width="6" height="8" rx="1" /></Icon>
const IconSets = () => <Icon><rect x="3" y="4" width="7" height="7" rx="1.5" /><rect x="14" y="4" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /></Icon>
const IconCards = () => <Icon><rect x="7" y="3" width="13" height="17" rx="2" /><path d="M4 7v12a2 2 0 0 0 2 2h9" /></Icon>

// Bouncer: if not logged in, show the "Members only" card instead of redirecting
function RequireAuth({ children, feature }) {
  const { user, loading } = useAuth()
  if (loading) {
    return <div className="h-64 rounded-panel shimmer" role="status" aria-label="Loading" />
  }
  if (!user) {
    return <LockedFeature feature={feature} />
  }
  return children
}

// Pages you reach from the nav. Everywhere else (a card, a set, a login page...) gets a Back button in the installed app,
// which has no browser Back button of its own. (Card pages already have their own Back button.)
const TOP_PAGES = ['/', '/sets', '/weekly', '/discovery', '/scanner', '/alerts', ...MY_CARDS.map(l => l.to)]

function BackButton() {
  const navigate = useNavigate()
  // react-router keeps the position in this visit's history: 0 = first page opened, so Back would leave the app
  const goBack = () => (window.history.state?.idx > 0 ? navigate(-1) : navigate('/'))
  return (
    <button type="button" onClick={goBack} aria-label="Back" data-testid="app-back"
      className="shrink-0 -ml-2 w-11 h-11 flex items-center justify-center rounded-full text-chalk hover:bg-chalk/10 transition-colors">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7" /></svg>
    </button>
  )
}

// ── Top bar (desktop + phone) ──
function Header({ requests }) {
  const { user, logout } = useAuth()
  const { pathname } = useLocation()
  const standalone = useStandalone()
  const t = THEME

  const linkClass = active =>
    `px-4 py-2 rounded-full text-sm font-semibold transition-colors ${active ? t.active : t.idle}`

  return (
    // pt-[env(safe-area-inset-top)]: in the installed app the page runs under the iPhone's clock and notch
    <header className={`sticky top-0 z-30 border-b backdrop-blur-md pt-[env(safe-area-inset-top)] ${t.bar}`}>
      <div className="max-w-7xl mx-auto px-4 md:px-6 h-16 md:h-20 flex items-center justify-between gap-4">
        <div className="flex items-center gap-1 min-w-0">
          {standalone && !TOP_PAGES.includes(pathname) && !pathname.startsWith('/card/') && <BackButton />}
          <Link to="/" className="shrink-0" aria-label="Buynder home">
            <img src="/buynder-logo.png" alt="Buynder" className="h-9 md:h-11 w-auto" />
          </Link>
        </div>

        {/* Desktop nav — 3 links + scan */}
        <nav aria-label="Main" className="hidden md:flex items-center gap-1">
          <NavLink to="/" end className={({ isActive }) => linkClass(isActive)}>Market</NavLink>
          {/* wide screens: Sets and Weekly directly; narrower: the same two (plus Sealed) inside one Browse menu */}
          <NavLink to="/sets" className={({ isActive }) => `${linkClass(isActive)} hidden lg:inline-flex`}>Sets</NavLink>
          <NavLink to="/weekly" className={({ isActive }) => `${linkClass(isActive)} hidden lg:inline-flex`}>Weekly</NavLink>
          <div className="lg:hidden"><BrowseMenu variant="bar" idle={t.idle} active={t.active} /></div>
          <NavLink to="/discovery" className={({ isActive }) => linkClass(isActive)}>{TRENDING}</NavLink>
          <Link to="/portfolio" className={linkClass(isMyCards(pathname))}
            aria-current={isMyCards(pathname) ? 'page' : undefined}>
            My cards
            <CountBadge count={requests} what="friend requests waiting" className="ml-1.5" testid="requests-badge-nav" />
          </Link>
          <NavLink to="/scanner" className={({ isActive }) => `${linkClass(isActive)} flex items-center gap-2`}>
            <IconScan /> Scan
          </NavLink>
        </nav>

        {/* Account */}
        <div className="flex items-center gap-2 text-sm font-semibold">
          {user ? (
            <>
              <Link to="/settings" title="Settings" className={`hidden sm:inline px-3 py-2 rounded-full transition-colors ${t.idle}`}>{user.username}</Link>
              <button onClick={logout} className={`px-4 py-2 rounded-full transition-colors ${t.secondary}`}>
                Log out
              </button>
            </>
          ) : (
            <>
              <Link to="/login" className={`px-3 py-2 rounded-full transition-colors ${t.idle}`}>Log in</Link>
              <Link to="/signup" className={`px-4 py-2 rounded-full transition-colors ${t.primary}`}>Sign up</Link>
            </>
          )}
        </div>
      </div>
    </header>
  )
}

// ── Floating pill nav (phones only) ──
function BottomNav({ requests }) {
  const { pathname } = useLocation()
  const t = THEME

  const items = [
    { to: '/', label: 'Market', icon: <IconMarket />, active: pathname === '/' },
    { menu: true },
    { to: '/discovery', label: TRENDING, icon: <IconMovers />, active: pathname === '/discovery' },
    { to: '/scanner', label: 'Scan', icon: <IconScan />, active: pathname === '/scanner' },
    { to: '/portfolio', label: 'My cards', icon: <IconCards />, active: isMyCards(pathname), badge: requests },
  ]

  return (
    <nav aria-label="Main"
      className="md:hidden fixed inset-x-0 z-40 flex justify-center pointer-events-none"
      style={{ bottom: 'calc(1rem + env(safe-area-inset-bottom))' }}>
      <div className={`pointer-events-auto relative flex items-center gap-1 rounded-full p-1.5 shadow-float ${t.pill}`}>
        {items.map(i => i.menu ? (
          <BrowseMenu key="browse" variant="pill" icon={<IconSets />} idle={t.pillIdle} active={t.pillActive} focus={t.pillFocus} />
        ) : (
          <Link key={i.to} to={i.to} aria-current={i.active ? 'page' : undefined}
            className={`relative flex flex-col items-center justify-center gap-0.5 w-[3.75rem] h-12 rounded-full text-[10px] font-semibold transition-colors focus-visible:outline-offset-1 ${t.pillFocus} ${i.active ? t.pillActive : t.pillIdle}`}>
            {i.icon}
            {i.label}
            <CountBadge count={i.badge} what="friend requests waiting" className="absolute top-0 right-1" testid="requests-badge-phone" />
          </Link>
        ))}
      </div>
    </nav>
  )
}

// ── Tabs shown on every "My cards" page ──
function MyCardsTabs({ requests }) {
  const { user } = useAuth()
  const { pathname } = useLocation()
  const [openOffers, setOpenOffers] = useState(0)          // trade offers from friends waiting for an answer: the number on the Trades tab
  useEffect(() => {
    if (!user) return
    let live = true
    const load = () => apiFetch('/trade-offers/count').then(r => r.ok ? r.json() : null).then(d => { if (live) setOpenOffers(d?.incoming_open || 0) }).catch(() => {})
    load()
    const onVisible = () => { if (document.visibilityState === 'visible') load() }      // back from another tab or app: the number may have changed
    window.addEventListener(OFFERS_CHANGED, load)
    document.addEventListener('visibilitychange', onVisible)
    return () => { live = false; window.removeEventListener(OFFERS_CHANGED, load); document.removeEventListener('visibilitychange', onVisible) }
  }, [user, pathname])
  const tabs = user?.alerts_enabled ? [...MY_CARDS, ALERTS_TAB] : MY_CARDS
  return (
    <nav aria-label="My cards" className="mb-8 -mx-4 px-4 overflow-x-auto">
      <div className="inline-flex gap-1 p-1 rounded-full glass">
        {tabs.map(l => (
          <NavLink key={l.to} to={l.to}
            className={({ isActive }) =>
              `px-4 py-2 rounded-full text-sm font-semibold whitespace-nowrap transition-colors ${
                isActive ? 'bg-chalk text-stage' : 'text-chalk-soft hover:text-chalk'
              }`}>
            {l.label}
            {l.to === '/trades' && openOffers > 0 && (
              <span className="ml-1.5 inline-flex min-w-5 h-5 px-1.5 items-center justify-center rounded-full bg-volt text-stage text-xs font-bold tabular-nums" data-testid="offers-badge">
                {openOffers}<span className="sr-only"> offers waiting</span>
              </span>
            )}
            {l.to === '/friends' && <CountBadge count={requests} what="friend requests waiting" className="ml-1.5" testid="requests-badge" />}
          </NavLink>
        ))}
      </div>
    </nav>
  )
}

// Opening a new page starts at the top. Without this the browser keeps the old scroll
// position, so a card opened from far down a list showed its bottom half and the Back
// button was off-screen. Back/forward (POP) is left alone.
function ScrollToTop() {
  const { pathname } = useLocation()
  const navType = useNavigationType()
  useEffect(() => {
    if (navType !== 'POP') window.scrollTo(0, 0)
  }, [pathname, navType])
  return null
}

// Wraps a page with the header, the right background, and the phone nav
function WithLayout({ children }) {
  const { pathname } = useLocation()
  const { user } = useAuth()
  const requests = useFriendRequestCount(user, pathname)

  return (
    // Phones: room at the bottom for the floating nav pill (60px tall, 16px up, plus the iPhone
    // home-bar inset), so the end of every page can scroll fully above it
    <div className={`min-h-screen flex flex-col pb-[calc(9rem+env(safe-area-inset-bottom))] md:pb-0 bg-showroom text-chalk`}>
      <Header requests={requests} />
      <main className="max-w-7xl mx-auto px-4 md:px-6 pt-6 md:pt-10 pb-12 md:pb-16 w-full flex-1">
        <AlertsBanner />
        <BrowseLimitNotice />
        {pathname === '/' && <InstallHint />}
        {isMyCards(pathname) && <MyCardsTabs requests={requests} />}
        {children}
      </main>
      <Footer />
      <BottomNav requests={requests} />
    </div>
  )
}

// /trending → /discovery, keeping any ?set=… filter
function TrendingRedirect() {
  const { search } = useLocation()
  return <Navigate to={`/discovery${search}`} replace />
}

function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <ScrollToTop />
        <Routes>
          {/* Full-screen, no header */}
          <Route path="/login" element={<Login />} />
          <Route path="/signup" element={<Signup />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/confirm-email" element={<ConfirmEmail />} />

          {/* Public */}
          <Route path="/" element={<WithLayout><Market /></WithLayout>} />
          <Route path="/card/saved/:productId" element={<WithLayout><CardDetail /></WithLayout>} />
          <Route path="/card/:poketraceId" element={<WithLayout><CardDetail /></WithLayout>} />
          <Route path="/shared/:token" element={<WithLayout><SharedView /></WithLayout>} />
          <Route path="/shared-with-me" element={<WithLayout><RequireAuth feature="shared collections"><SharedWithMe /></RequireAuth></WithLayout>} />
          <Route path="/sealed" element={<WithLayout><Sealed /></WithLayout>} />
          <Route path="/sealed/:id" element={<WithLayout><SealedProduct /></WithLayout>} />
          <Route path="/weekly" element={<WithLayout><Weekly /></WithLayout>} />
          <Route path="/weekly/:slug" element={<WithLayout><Weekly /></WithLayout>} />
          <Route path="/sets" element={<WithLayout><Sets /></WithLayout>} />
          <Route path="/sets/:slug" element={<WithLayout><SetPage /></WithLayout>} />
          <Route path="/discovery" element={<WithLayout><Discovery /></WithLayout>} />
          <Route path="/privacy" element={<WithLayout><Privacy /></WithLayout>} />
          <Route path="/terms" element={<WithLayout><Terms /></WithLayout>} />
          <Route path="/goodbye" element={<WithLayout><Goodbye /></WithLayout>} />
          {/* The page is called Trending (names.js); its address stays /discovery so old links keep working */}
          <Route path="/trending" element={<TrendingRedirect />} />

          {/* Protected — shows "Members only" card if logged out */}
          <Route path="/invite/:token" element={<WithLayout><Invite /></WithLayout>} />
          <Route path="/friends" element={<WithLayout><RequireAuth feature="friends"><Friends /></RequireAuth></WithLayout>} />
          <Route path="/friends/:id" element={<WithLayout><RequireAuth feature="friends"><FriendView /></RequireAuth></WithLayout>} />
          <Route path="/portfolio" element={<WithLayout><RequireAuth feature="your portfolio"><Portfolio /></RequireAuth></WithLayout>} />
          <Route path="/collection" element={<WithLayout><RequireAuth feature="your collection"><Collection /></RequireAuth></WithLayout>} />
          <Route path="/watchlist" element={<WithLayout><RequireAuth feature="your watchlist"><Watchlist /></RequireAuth></WithLayout>} />
          <Route path="/alerts" element={<WithLayout><RequireAuth feature="price alerts"><Alerts /></RequireAuth></WithLayout>} />
          <Route path="/unsubscribe/:token" element={<WithLayout><Unsubscribe /></WithLayout>} />
          <Route path="/sold" element={<WithLayout><RequireAuth feature="your sold history"><Sold /></RequireAuth></WithLayout>} />
          <Route path="/trades" element={<WithLayout><RequireAuth feature="trades"><Trades /></RequireAuth></WithLayout>} />
          <Route path="/scanner" element={<WithLayout><RequireAuth feature="the scanner"><Scanner /></RequireAuth></WithLayout>} />
          <Route path="/scan-history" element={<WithLayout><RequireAuth feature="scan history"><ScanHistory /></RequireAuth></WithLayout>} />
          <Route path="/settings" element={<WithLayout><RequireAuth feature="your settings"><Settings /></RequireAuth></WithLayout>} />

          {/* Anything else */}
          <Route path="*" element={<WithLayout><NotFound /></WithLayout>} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  )
}

export default App