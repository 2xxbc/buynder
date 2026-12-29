import { Link } from 'react-router-dom'

// Shared layout for /privacy and /terms: a short note on who wrote it, then numbered plain-language sections.
// sections: [{ title, body: [paragraph or [list items]] }]
const MAIL = 'support@buyndermarket.com'

// the contact address becomes a mail link wherever a sentence names it
const linked = text => text.split(MAIL).flatMap((part, i) => (i === 0 ? part : [
  <a key={i} href={`mailto:${MAIL}`} className="underline underline-offset-4 hover:text-volt break-words">{MAIL}</a>, part,
]))
export default function LegalPage({ title, updated, intro, sections }) {
  return (
    <article className="max-w-3xl mx-auto">
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">{title}</h1>
      <p className="text-chalk-soft mt-2">Last updated {updated}</p>

      <p className="text-sm text-chalk-soft mt-4">This page is written in plain language and was not written by a lawyer.</p>

      <p className="mt-8 text-lg leading-relaxed">{intro}</p>

      <div className="glass rounded-panel p-6 sm:p-8 mt-8 space-y-8">
        {sections.map((s, i) => (
          <section key={s.title} aria-labelledby={`legal-${i}`}>
            <h2 id={`legal-${i}`} className="font-display text-xl font-semibold">{i + 1}. {s.title}</h2>
            <div className="mt-3 space-y-3 leading-relaxed text-chalk">
              {s.body.map((part, j) => Array.isArray(part)
                ? <ul key={j} className="list-disc pl-5 space-y-1.5">{part.map(item => <li key={item}>{linked(item)}</li>)}</ul>
                : <p key={j}>{linked(part)}</p>)}
            </div>
          </section>
        ))}
      </div>

      <p className="text-sm text-chalk-soft mt-6">
        See also: <Link to="/privacy" className="underline underline-offset-4 hover:text-chalk">Privacy</Link>,{' '}
        <Link to="/terms" className="underline underline-offset-4 hover:text-chalk">Terms</Link>.
        You can delete your account any time in <Link to="/settings" className="underline underline-offset-4 hover:text-chalk">Settings</Link>.
      </p>
    </article>
  )
}
