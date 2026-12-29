import { money, SIGN_NOTE } from './ui'

// Lightly played plus and minus on the card page: the price each one would have and how it was made, in plain words.
// Shown only once the server has the database change for signs (the card-prices answer carries lp_signs). A person picks a sign by hand when
// adding the card; Grade check never does.   props: signs = { '+': { name, price, status, note }, '-': {...} }
export default function LpSigns({ signs }) {
  if (!signs) return null
  return (
    <div className="mt-5 pt-4 border-t border-chalk/10" data-testid="lp-signs">
      <h3 className="text-sm font-semibold">Lightly played plus and minus</h3>
      <ul className="mt-2 grid gap-2 sm:grid-cols-2">
        {['+', '-'].map(s => {
          const x = signs[s]
          if (!x) return null
          return (
            <li key={s} className="rounded-chip bg-chalk/[0.06] px-3 py-2.5" data-testid={`lp-sign-${s === '+' ? 'plus' : 'minus'}`}>
              <p className="text-xs text-chalk-soft">{x.name}</p>
              <p className="mt-0.5 font-bold tabular-nums">
                {x.price != null ? money(x.price) : <span className="text-xs font-semibold text-chalk-soft">No price</span>}
                {x.status === 'low' && <span className="ml-2 text-xs font-normal text-chalk-soft">Low data</span>}
              </p>
              <p className="mt-1 text-xs text-chalk-soft">{x.note}</p>
            </li>
          )
        })}
      </ul>
      <p className="mt-2 text-xs text-chalk-soft">{SIGN_NOTE}</p>
    </div>
  )
}
