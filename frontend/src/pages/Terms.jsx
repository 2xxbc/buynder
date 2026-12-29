import LegalPage from '../components/LegalPage'

// Plain-language terms for a small hobby site with open signup. Not written by a lawyer.
const SECTIONS = [
  {
    title: 'The basics',
    body: [
      'Buynder (buyndermarket.com) is a free hobby site for tracking Pokémon card prices and your own collection. ' +
        'It is a personal project run from a home server in the United States, not a company. By using it you agree to these terms. If you don\'t agree, please don\'t use the site.',
    ],
  },
  {
    title: 'Accounts',
    body: [
      [
        'Anyone can sign up. One account per person; keep your password to yourself. Accounts made by bots, or to abuse the site, may be removed.',
        'You\'re responsible for what happens under your account. Tell us at support@buyndermarket.com if you think someone else got in.',
        'You can delete your account any time in Settings.',
      ],
    ],
  },
  {
    title: 'Prices are information, not advice',
    body: [
      'Prices come from PokeTrace and TCGplayer data (graded card prices are eBay sales) and can be late, incomplete or wrong. Charts, trends and portfolio values are estimates. ' +
        'Nothing on Buynder is financial advice: check prices yourself before you buy, sell or trade.',
    ],
  },
  {
    title: 'Fair use',
    body: [
      'Please don\'t:',
      [
        'copy our prices automatically (with bots or scripts), scrape the site or its API, or use it to build a competing price database',
        'try to get around rate limits, logins or other security measures',
        'upload anything illegal or that isn\'t yours to share',
        'use share links to harass anyone',
      ],
      'We may suspend accounts that do these things.',
    ],
  },
  {
    title: 'Your content',
    body: [
      'Your collection, trades and notes stay yours. You let us store and show them to you, and to the people you share a link with, only so the site can work.',
    ],
  },
  {
    title: 'Trademarks',
    body: [
      'Pokémon and all related names are trademarks of Nintendo, The Pokémon Company, Creatures and GAME FREAK. Buynder is not affiliated with, endorsed or sponsored by them. Card images are shown for identification only.',
    ],
  },
  {
    title: 'No guarantees',
    // The liability sentence has not been checked by a lawyer.
    body: [
      'Buynder is provided "as is". It may have bugs, go offline or lose data, and features may change or end. ' +
        'To the extent the law allows, Buynder and the person who runs it aren\'t liable for losses from using the site, including trading decisions based on its prices.',
    ],
  },
  {
    title: 'Changes and ending',
    body: [
      'We may update these terms; the date at the top will change and members will be told about important changes. ' +
        'We may close the site or an account, and will give notice where we reasonably can so you can save your data.',
    ],
  },
  {
    title: 'Contact',
    body: ['support@buyndermarket.com'],
  },
]

export default function Terms() {
  return (
    <LegalPage
      title="Terms"
      updated="December 29, 2026"
      intro="Short version: it's a free hobby site, prices can be wrong and aren't financial advice, and please use it fairly."
      sections={SECTIONS}
    />
  )
}
