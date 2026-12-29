// The four alert rules, as /create-alert takes them (alerts/rules.py checks them again on the server)
export const ALERT_RULES = [
  { value: 'drop_pct', label: 'Drops by %', unit: '%', placeholder: '10' },
  { value: 'rise_pct', label: 'Rises by %', unit: '%', placeholder: '15' },
  { value: 'below', label: 'Falls below $', unit: '$', placeholder: '20.00' },
  { value: 'above', label: 'Rises above $', unit: '$', placeholder: '100.00' },
]
export const EMPTY_ALERT = { rule: 'drop_pct', value: '', min_change: '' }
