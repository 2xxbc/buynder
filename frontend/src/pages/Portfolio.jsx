import { useState, useEffect } from 'react'
import { apiFetch } from '../config'
import CardImage from '../components/CardImage'
import CardLink from '../components/CardLink'
import Change from '../components/Change'
import Stat from '../components/Stat'
import useSealedHoldings from '../components/useSealedHoldings'
import { Link } from 'react-router-dom'
import { btn, money, signedMoney, upDown } from '../components/ui'

function MoverPanel({ title, card }) {
  return (
    <section className="glass rounded-panel p-5 sm:p-6">
      <h2 className="font-semibold mb-4">{title}</h2>
      <div className="flex items-center gap-4">
        <CardLink id={card.poketrace_id} picture className="shrink-0"><CardImage src={card.image_url} alt={card.poketrace_id ? '' : card.name} className="w-20 shadow-float" /></CardLink>
        <div className="min-w-0">
          <p className="font-display text-lg font-semibold leading-tight break-words"><CardLink id={card.poketrace_id}>{card.name}</CardLink></p>
          <p className="text-sm text-chalk-soft">{card.set_name}</p>
          <p className="mt-2 text-xl"><Change value={card.change_pct} /></p>
        </div>
      </div>
    </section>
  )
}

function Portfolio() {
  const sealed = useSealedHoldings()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    apiFetch('/portfolio')
      .then(res => res.json())
      .then(d => {
        setData(d)
        setLoading(false)
      })
      .catch(() => setLoading(false))
  }, [])

  if (loading) {
    return (
      <div className="grid grid-cols-2 md:grid-cols-3 gap-3 sm:gap-4" aria-hidden="true">
        {[0, 1, 2, 3, 4, 5].map(i => <div key={i} className="h-24 rounded-panel shimmer" />)}
      </div>
    )
  }
  if (!data) return <p className="text-chalk-soft">No data.</p>

  return (
    <>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight mb-6">Portfolio</h1>

      {!data.binder_worth && !data.total_paid && !data.total_sold && (
        <div className="glass rounded-panel text-center py-12 px-6 mb-8">
          <p className="font-semibold">Your portfolio is empty.</p>
          <p className="text-sm text-chalk-soft mt-1">Add cards to your collection and your worth, profit and loss show up here.</p>
          <Link to="/collection" className={`${btn.primary} mt-4`}>Add cards</Link>
        </div>
      )}

      <div className="grid grid-cols-2 md:grid-cols-3 gap-3 sm:gap-4 mb-8">
        <Stat label="Binder worth" value={money(data.binder_worth)}
          note={data.no_price_count > 0 ? `Leaves out ${data.no_price_count} ${data.no_price_count === 1 ? 'card' : 'cards'} with no recent sales` : undefined} />
        <Stat label="Total paid" value={money(data.total_paid)} />
        <Stat label="Unrealized P&L" value={signedMoney(data.unrealized_pnl)} valueClass={upDown(data.unrealized_pnl)}
          note={data.unpriced_count > 0 ? `Leaves out ${data.unpriced_count} ${data.unpriced_count === 1 ? 'card' : 'cards'} with no price paid` : undefined} />
        <Stat label="Total sold" value={money(data.total_sold)} />
        <Stat label="Realized P&L" value={signedMoney(data.realized_pnl)} valueClass={upDown(data.realized_pnl)} />
        <Stat label="Total P&L" value={signedMoney(data.total_pnl)} valueClass={upDown(data.total_pnl)} />
      </div>

      {sealed.stats && sealed.items.length > 0 && (
        <section className="mb-8" aria-labelledby="sealed-portfolio">
          <h2 id="sealed-portfolio" className="font-display text-lg font-semibold mb-3">Sealed products <span className="text-sm font-normal text-chalk-soft">(counted separately from the cards above)</span></h2>
          <div className="grid grid-cols-3 gap-3 sm:gap-4">
            <Stat label="Sealed worth" value={money(sealed.stats.total_value)} />
            <Stat label="Sealed paid" value={money(sealed.stats.total_paid)} />
            <Stat label="Sealed P&L" value={signedMoney(sealed.stats.unrealized_pnl)} valueClass={upDown(sealed.stats.unrealized_pnl)} />
          </div>
        </section>
      )}

      <p className="text-xs text-chalk-soft mb-8 max-w-2xl">
        How the numbers are made: Near Mint cards use the TCGplayer Market price. Other conditions use their own recent sales
        (PokeTrace), or the market price marked "(NM)" when they have none. Realized P&L is what you sold minus what you paid.
      </p>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {data.biggest_gainer && <MoverPanel title="Biggest gainer" card={data.biggest_gainer} />}
        {data.biggest_loser && <MoverPanel title="Biggest loser" card={data.biggest_loser} />}
      </div>
    </>
  )
}

export default Portfolio
