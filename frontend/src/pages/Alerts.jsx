import { useEffect, useId, useState } from 'react'
import { momentDate } from '../components/moment'
import { Link, useSearchParams } from 'react-router-dom'
import { API_URL, apiFetch } from '../config'
import CardImage from '../components/CardImage'
import { btn, field, label, money } from '../components/ui'
import MoneyInput from '../components/MoneyInput'
import { readMoney } from '../components/salePrice'

const DELIVERY = [
  { value: 'both', label: 'Both' },
  { value: 'discord', label: 'Discord' },
  { value: 'email', label: 'Email' },
  { value: 'off', label: 'Off' },
]

// What came back from "Link Discord account" (/discord/callback sends you here with ?discord=...)
const LINK_RESULT = {
  linked: ['ok', 'Discord is linked. Your daily alerts will come as a direct message from the Buynder bot.'],
  linked_not_joined: ['warn', "Discord is linked, but we couldn't add you to the Buynder server, so the bot may not be able to message you. Join the server from the Discord link in the footer."],
  cancelled: ['warn', 'Linking was cancelled on Discord. Nothing changed.'],
  expired: ['warn', 'That link expired. Please press "Link Discord account" again.'],
  taken: ['warn', 'That Discord account is already linked to another Buynder account.'],
  not_configured: ['warn', "Discord alerts aren't set up on the server yet."],
  not_ready: ['warn', "Price alerts aren't switched on yet."],
  error: ['warn', "Discord didn't answer as expected. Please try again in a minute."],
}

function Alerts() {
  const id = useId()
  const [params, setParams] = useSearchParams()
  const [settings, setSettings] = useState(null)
  const [form, setForm] = useState(null)
  const [alerts, setAlerts] = useState(null)   // null = still loading
  const [alertsFailed, setAlertsFailed] = useState(false)
  const [max, setMax] = useState(25)
  const [ready, setReady] = useState(true)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const result = LINK_RESULT[params.get('discord')]

  function load() {
    apiFetch('/alert-settings')
      .then(r => r.json().then(d => ({ ok: r.ok, d })))
      .then(({ ok, d }) => {
        if (!ok) { setReady(false); return }
        setSettings(d)
        setForm({ delivery: d.delivery, email_kind: d.email_kind, email_min_pct: String(d.email_min_pct || '') })
      })
      .catch(() => setError('Could not load your alert settings. Reload the page to try again.'))
    apiFetch('/alerts').then(r => { if (!r.ok) throw new Error('alerts'); return r.json() }).then(d => {
      setAlerts(d.alerts || [])
      setMax(d.max || 25)
      if (d.ready === false) setReady(false)
    }).catch(() => { setAlertsFailed(true); setAlerts(prev => prev || []) })
  }
  useEffect(load, [])

  async function save(e) {
    e.preventDefault()
    setMessage(''); setError('')
    const minPct = String(form.email_min_pct ?? '').trim() === '' ? { value: 0 } : readMoney(form.email_min_pct, { word: 'percent' })
    if (minPct.error) { setError(minPct.error); return }
    setSaving(true)
    try {
      const res = await apiFetch('/alert-settings', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...form, email_min_pct: minPct.value }),
      })
      const d = await res.json()
      if (!res.ok) { setError(d.error || 'Could not save. Check the form and try again.'); return }
      setSettings(d)
      setMessage('Saved')
    } catch {
      setError('Could not reach the server. Please try again.')
    } finally {
      setSaving(false)
    }
  }

  async function unlink() {
    if (!confirm('Unlink your Discord account? Discord alerts stop until you link it again.')) return
    await apiFetch('/discord/unlink', { method: 'POST' }).catch(() => {})
    load()
  }

  async function remove(alertId) {
    await apiFetch(`/delete-alert/${alertId}`, { method: 'DELETE' }).catch(() => {})
    setAlerts(list => list.filter(a => a.id !== alertId))
  }

  if (!ready) {
    return (
      <>
        <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Alerts</h1>
        <p className="text-chalk-soft mt-3 max-w-2xl">Price alerts aren't switched on yet. Check back soon.</p>
      </>
    )
  }

  const wantsDiscord = form && (form.delivery === 'discord' || form.delivery === 'both')
  const wantsEmail = form && (form.delivery === 'email' || form.delivery === 'both')
  const note = !settings || !form ? null
    : form.delivery === 'off' ? 'Alerts are off. Your rules stay saved, and nothing is sent.'
      : wantsDiscord && !settings.discord && !(wantsEmail && settings.email_available) ? 'Link your Discord account below to get these.'
        : wantsEmail && !settings.email_available && !(wantsDiscord && settings.discord) ? "Email alerts aren't switched on yet. Link Discord to get alerts now."
          : null

  return (
    <>
      <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Alerts</h1>
      <p className="text-chalk-soft mt-2 max-w-2xl">
        One message a day with every alert that triggered. Only prices backed by a real sale in the last 30 days count, so a
        stale price never sets one off.
      </p>

      {result && (
        <div role="status" className={`mt-5 max-w-2xl rounded-panel px-5 py-4 text-sm bg-chalk/[0.06] border ${result[0] === 'ok' ? 'border-up-bright/40' : 'border-volt/40'}`}>
          <p>{result[1]}</p>
          <button type="button" className="mt-2 text-chalk-soft underline underline-offset-4 hover:text-chalk"
            onClick={() => { params.delete('discord'); setParams(params, { replace: true }) }}>Dismiss</button>
        </div>
      )}

      {form && settings && (
        <form onSubmit={save} className="glass rounded-panel p-5 sm:p-6 mt-6 max-w-2xl">
          <h2 className="font-display text-xl font-semibold">How you get them</h2>
          <fieldset className="mt-4">
            <legend className={label}>Delivery</legend>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {DELIVERY.map(d => (
                <label key={d.value} className={`cursor-pointer rounded-full border px-4 py-2.5 text-center text-sm font-semibold transition-colors focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-chalk ${form.delivery === d.value ? 'bg-chalk text-stage border-chalk' : 'border-chalk/15 hover:bg-chalk/5'}`}>
                  <input type="radio" name="delivery" value={d.value} checked={form.delivery === d.value} className="sr-only"
                    onChange={() => { setForm({ ...form, delivery: d.value }); setMessage('') }} />
                  {d.label}
                </label>
              ))}
            </div>
          </fieldset>
          {note && <p className="text-sm text-chalk-soft mt-3" role="note">{note}</p>}

          <div className="mt-6 border-t border-stage-line pt-5">
            <h3 className="font-semibold">Discord</h3>
            {settings.discord ? (
              <div className="flex flex-wrap items-center gap-3 mt-2">
                <p className="text-sm">Linked as <span className="font-semibold">{settings.discord.username}</span></p>
                <button type="button" onClick={unlink} className={btn.danger}>Unlink</button>
              </div>
            ) : settings.discord_available ? (
              <>
                <p className="text-sm text-chalk-soft mt-1">The Buynder bot sends your daily alerts as a direct message. Linking adds you to the Buynder server, so the bot is allowed to message you. We only keep your Discord user ID and username.</p>
                <a href={`${API_URL}/discord/link`} className={`${btn.secondary} mt-3`}>Link Discord account</a>
              </>
            ) : (
              <p className="text-sm text-chalk-soft mt-1">Discord alerts aren't set up on the server yet.</p>
            )}
          </div>

          <div className="mt-6 border-t border-stage-line pt-5">
            <h3 className="font-semibold">Email</h3>
            {!settings.email_available && <p className="text-sm text-chalk-soft mt-1">Email alerts aren't switched on yet. Your choices below are saved for when they are.</p>}
            <div className="grid sm:grid-cols-2 gap-3 mt-3">
              <div>
                <label htmlFor={`${id}-kind`} className={label}>Email me about</label>
                <select id={`${id}-kind`} value={form.email_kind} onChange={e => setForm({ ...form, email_kind: e.target.value })} className={field}>
                  <option value="both">Drops and rises</option>
                  <option value="drops">Only drops</option>
                  <option value="rises">Only rises</option>
                </select>
              </div>
              <div>
                <label htmlFor={`${id}-min`} className={label}>Leave out moves under (%)</label>
                <MoneyInput id={`${id}-min`} unit="percent" word="percent" placeholder="0"
                  value={form.email_min_pct} onChange={e => setForm({ ...form, email_min_pct: e.target.value })} />
              </div>
            </div>
            <p className="text-xs text-chalk-soft mt-2">Every alert email has a one-click unsubscribe link.</p>
          </div>

          <div className="flex flex-wrap items-center gap-3 mt-6">
            <button type="submit" disabled={saving} className={btn.primary}>{saving ? 'Saving…' : 'Save'}</button>
            {message && <p className="text-sm text-up-bright" role="status">{message}</p>}
            {error && <p className="text-sm text-down-bright" role="alert">{error}</p>}
          </div>
        </form>
      )}

      <section className="mt-8 max-w-3xl" aria-labelledby={`${id}-list`}>
        <h2 id={`${id}-list`} className="font-display text-xl font-semibold mb-3">
          Your alerts {alerts && <span className="text-chalk-soft">({alerts.length} of {max})</span>}
        </h2>
        {alerts === null ? (
          <p className="text-chalk-soft" role="status">Loading your alerts…</p>
        ) : alertsFailed ? (
          <p className="text-chalk-soft" role="alert">Could not load your alerts. Reload the page to try again.</p>
        ) : alerts.length === 0 ? (
          <p className="text-chalk-soft">No alerts yet. Open a card from your <Link to="/watchlist" className="underline underline-offset-4 hover:text-chalk">watchlist</Link> or <Link to="/collection" className="underline underline-offset-4 hover:text-chalk">collection</Link> and press Price alert.</p>
        ) : (
          <ul className="glass rounded-panel divide-y divide-stage-line">
            {alerts.map(a => (
              <li key={a.id} className="flex items-center gap-3 sm:gap-4 p-3 sm:p-4">
                <CardImage src={a.image_url} alt={a.name} className="w-10 sm:w-12 shrink-0" />
                <div className="min-w-0 flex-1">
                  <Link to={`/card/${a.poketrace_id || a.product_id}`} className="font-semibold hover:underline underline-offset-4 break-words">{a.name}</Link>
                  <p className="text-xs text-chalk-soft truncate">{a.set_name}</p>
                  <p className="text-sm mt-0.5">When it {a.text}</p>
                  <p className="text-xs text-chalk-soft">
                    {a.last_triggered_at ? `Last alert ${momentDate(a.last_triggered_at)} at ${money(a.last_trigger_price)}`
                      : a.last_price != null ? `Waiting. Last checked price ${money(a.last_price)}` : 'Waiting for its first honest price'}
                  </p>
                </div>
                <button type="button" onClick={() => remove(a.id)} className={btn.danger} aria-label={`Remove the alert on ${a.name}`}>Remove</button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  )
}

export default Alerts
