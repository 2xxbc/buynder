// What is inside the Browse menu (see BrowseMenu.jsx)
export const BROWSE_LINKS = [
  { to: '/sets', label: 'Sets', note: 'Every set, singles and sealed' },
  { to: '/weekly', label: 'Weekly', note: 'This week\'s biggest gainers and drops' },
  { to: '/sealed', label: 'Sealed products', note: 'Boxes, bundles and tins' },
]
export const isBrowsePath = path => BROWSE_LINKS.some(l => path === l.to || path.startsWith(l.to + '/'))

