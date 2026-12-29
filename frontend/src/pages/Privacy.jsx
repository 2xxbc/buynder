import LegalPage from '../components/LegalPage'

// Plain language, written from what the code does (app.py, the cron jobs, the frontend) as of December 2026. Not written
// by a lawyer. Update it, and the date below, whenever a feature starts collecting, keeping or sharing something new.
const SECTIONS = [
  {
    title: 'Who runs Buynder',
    body: [
      'Buynder (buyndermarket.com) is a personal project run from a home server in the United States. ' +
        'It is not a company. Questions about your data: support@buyndermarket.com.',
    ],
  },
  {
    title: 'What we collect',
    body: [
      'Only what the site needs to work:',
      [
        'Your account: username, email address, and your password, stored only as a one-way scrambled "hash" (bcrypt). Nobody, including us, can read your password.',
        'What you add: cards on your watchlist, your collection (condition, quantity, price paid), cards you mark sold, trades you log, and share links you create.',
        'Who opened your share links: when a logged-in member opens one, we record their username, when they first and last opened it and how many times, so you can see who has viewed it. Anyone without an account who opens a link is counted as a guest: we store only a scrambled code made from their network address and browser (different for every link, so it cannot be followed from link to link or traced back to a person), plus when and how many times.',
        'Friends: the invite links you make (with when they expire and how many people used them), who you are friends with, and whether you let friends see your collection and your watchlist (both start off). Friends only ever see card names, sets, conditions, quantities and prices, never what you paid. If you add someone by username: the requests you send and get (with dates and whether they were turned down or cancelled), the people you block, and when you pressed Send in the last day (to limit how often). Trade offers between friends are kept too.',
        'When you were last active (date and time), used only to count active members.',
        'Email confirmation: after you sign up we email a link to the address on your account so you can confirm it is yours. We keep only a scrambled code of that link, it works once and stops working after 3 days, and we keep whether and when you confirmed. Not confirming blocks nothing.',
        'Devices: when you log in, your browser gets a long random marker. We keep a scrambled version of it (never the marker itself), when that device was first and last used, and at most 20 per account; devices unused for a year are forgotten. This is only so we can email you when a new device logs in. We do not store or email IP addresses or locations. We also keep a short log of which of these account emails were sent and when, only to keep the limits (a few per hour or day).',
        'Login limits: to stop people guessing passwords we count recent login, signup and password tries. The counts are kept under a scrambled key (never your address, email or username) and are deleted within hours. When your password changes (in Settings or by a reset) we email you a short note about it.',
        'Copy limits: to stop our price list being copied, we count how many cards are opened per day from your connection or account, and which pages were already counted, under a scrambled key (never your address or username). These are deleted soon after the day ends.',
        'Password reset: if you ask to reset your password, we email a one-time link to the address on your account. We keep only a scrambled code of that link, not the link itself, and it stops working after 45 minutes or one use.',
        'Price alerts, if you set any: which cards, your rules (for example "drops 10%"), and how you want them delivered (email, Discord, both, or off).',
        'If you link Discord: your Discord user ID and username, so our bot can send you alert messages. Nothing else from your Discord account. Unlink it any time.',
        'Scanner photos are read to find the card name and then thrown away. The one exception is the site owner\'s own scans, which are kept for 90 days. A short record of each scan result (what the scanner read, which cards it suggested and which one you picked, but not your photo) is kept for 90 days to improve the scanner.',
        'Grade check photos are measured on our own server and then thrown away. They are never saved. Each request leaves one technical line in a server log (time, your user number, photo size, whether it worked, how long it took) and nothing from the photo.',
        'If you choose to save a grade check, we keep the numbers (our grade and the four scores), the card name, the day, and the real grade you enter, never the photo, until you delete it or delete your account.',
      ],
      'We don\'t collect your real name, address, payment details or location, and there are no ads or tracking pixels.',
    ],
  },
  {
    title: 'Cookies',
    body: [
      'Two cookies. The login cookie keeps you signed in. The device cookie is a long random marker that lets us tell a device you have used before from a new one (see Devices above); it lasts about a year. Neither can be read by scripts on the page, and on buyndermarket.com both are only ever sent over a secure (https) connection. No advertising or analytics cookies.',
    ],
  },
  {
    title: 'Who else sees anything',
    body: [
      'We never sell or rent your data. A few services are involved in running the site:',
      [
        'Cloudflare carries all traffic to buyndermarket.com (like a secure front door), so it sees visitors\' IP addresses and the pages they request.',
        'Google Fonts: your browser downloads the site\'s fonts from Google, which sees your IP address.',
        'PokeTrace provides card prices. We send it card searches and card ids, never anything about you.',
        'Card pictures are loaded by your browser straight from the picture servers of PokeTrace and TCGplayer, which see your IP address.',
        'If you email us, your message and address go through Cloudflare and land in our Gmail inbox.',
        'Discord: if you link your account, our bot (Buynder) sends you a daily alert message there. Discord sees that message, like any message you get.',
        'Resend (our email provider): sends the confirm-your-email message, the "new login" message, and password reset emails to the address on your account and, if you turn them on, alert emails. Resend sees that address and the message. Every alert email has a one-click unsubscribe.',
        'An AI writing service turns simple site counts (like how many members were active today) into short internal reports for the owner. No usernames, emails or collections are sent.',
        'People you share a link with see what you put in it (your collection, watchlist and trades, including trade notes) while the link is active, and what you paid only if you tick that. You can turn a link off any time.',
        'Your friends see your collection and watchlist only if you switch that on in Friends, and only until you switch it off or remove them.',
      ],
    ],
  },
  {
    title: 'How long we keep it',
    body: [
      'For as long as you have an account. Server logs (errors and failed logins, without usernames or addresses) have no fixed deletion date.',
      'The database is backed up every night and those backups are kept for 14 days. Before a database update we also take an extra backup, ' +
        'which is kept longer, until we delete it by hand. Deleted data can stay in that extra copy until then.',
    ],
  },
  {
    title: 'Your choices',
    body: [
      [
        'See and change your data on the My cards pages at any time.',
        'Delete your account in Settings. This immediately deletes your watchlist, collection, sold history, trades, share links, invite links, friendships, friend requests and blocks, sealed products, saved grade checks, scan records, price alerts and alert settings, your linked Discord account, and the account itself with your last-active time (see How long we keep it for backups).',
        'Ask for a copy of your data, or ask anything else, at support@buyndermarket.com.',
      ],
    ],
  },
  {
    title: 'Security',
    body: [
      'Passwords are hashed, logins are rate-limited, and buyndermarket.com is served over https through Cloudflare. No system is perfect: if we ever learn your data was exposed, we\'ll tell you by email.',
    ],
  },
  {
    title: 'Children',
    // 13 is the age in the United States (COPPA). Signup does not ask for an age.
    body: ['Buynder isn\'t meant for children under 13, and we don\'t knowingly let them sign up.'],
  },
  {
    title: 'Changes',
    body: ['If this policy changes in a way that matters, we\'ll update the date at the top and tell members by email or on the site.'],
  },
]

export default function Privacy() {
  return (
    <LegalPage
      title="Privacy"
      updated="December 29, 2026"
      intro="Short version: we keep only what you put into Buynder, we never sell it, and you can delete your account and what is in it yourself."
      sections={SECTIONS}
    />
  )
}
