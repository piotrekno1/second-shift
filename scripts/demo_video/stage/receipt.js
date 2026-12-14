// The night's bill, as receipt rows. The video prints it and the share image
// shows it, from the costs seed.py recorded for the night's runs.
const money = (value) => `$${value.toFixed(2)}`

export function receiptRows(config) {
  const bill = config.bill ?? []
  const total = bill.reduce((sum, item) => sum + item.cost, 0)
  const night = new Date(config.alert ?? Date.now()).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
  const row = (left, right, cls = '') => `<div class="row ${cls}"><span>${left}</span><span>${right}</span></div>`
  return [
    '<div class="row head">SECONDSHIFT</div>',
    `<div class="row sub">acme/platform · night of ${night}</div>`,
    '<div class="row rule"></div>',
    ...bill.map((item) => row(`${item.time}  ${item.job}`, money(item.cost))),
    '<div class="row rule"></div>',
    row('Hours of sleep lost', '0'),
    '<div class="row rule double"></div>',
    row('TOTAL', money(total), 'due'),
    '<div class="row sub">Model tokens, paid to your provider</div>',
  ]
}
