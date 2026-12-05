const KEY = 'stockWatchlist'
const { stockStatus } = require('./stock-status')
const { SAFE_LABEL, statusLabel } = require('./tool-copy')
const LIMIT = 8
const metricLabels = ['3日', '同向', '10日', '30日']
const validCode = code => typeof code === 'string' && /^\d{6}\.(SH|SZ|BJ)$/.test(code)

function entry(stock) {
  const code = stock && stock.ts_code
  if (!validCode(code)) return null
  return { ts_code: code, symbol: code.split('.')[0], name: String(stock.name || code.split('.')[0]) }
}

function normalize(stored) {
  if (!Array.isArray(stored)) return []
  const stocks = new Map()
  for (const item of stored) {
    const stock = entry(item)
    if (stock && !stocks.has(stock.ts_code)) stocks.set(stock.ts_code, stock)
    if (stocks.size === LIMIT) break
  }
  return Array.from(stocks.values())
}

function read() {
  try { return normalize(wx.getStorageSync(KEY)) } catch (_) { return [] }
}

function save(stocks) {
  wx.setStorageSync(KEY, normalize(stocks))
}

function metric(warning, label, isCount) {
  const progress = warning && warning.progress
  const value = warning && warning.currentText
  const unavailable = !warning || warning.tone === 'unknown' || !Number.isFinite(progress)
  if (unavailable) {
    return {
      label,
      value: value === '暂不适用' ? '不适用' : value === '待核验' ? '待核验' : '—',
      tone: 'unknown',
      unavailable: true,
      description: warning && warning.remainingText ? `${label} ${warning.remainingText}` : ''
    }
  }
  if (isCount) {
    const { count, countLimit: limit, countDirection } = warning
    if (Number.isInteger(limit) && limit > 0 && limit <= 10 && Number.isInteger(count) && count >= 0) {
      return {
        label,
        value: `${count}/${limit}`,
        direction: countDirection === 'down' ? '跌' : countDirection === 'up' ? '涨' : '',
        tone: warning.labelTone,
        ticks: Array.from({ length: limit }, (_, index) => ({ id: index, filled: index < count })),
        description: `${warning.title} ${value}，${warning.target}，${warning.remainingText}`
      }
    }
    return { label, value: '—', tone: 'unknown', unavailable: true }
  }
  return {
    label,
    value,
    tone: warning.labelTone,
    progress: Math.min(100, Math.max(0, progress)),
    description: `${warning.title} ${value}，${warning.target}，${warning.remainingText}`
  }
}

function summarize(detail, signals, { stale = false } = {}) {
  const { warnings } = signals
  const status = stockStatus(detail, signals, { stale, ignoreOrdinary: true })
  const { state, badges } = status
  return {
    name: detail.name,
    state, badges,
    triggered: status.triggeredItems.length > 0,
    change: ['suspended', 'terminated'].includes(state) ? '—' : Number.isFinite(Number.parseFloat(String(detail.change).replace('−', '-'))) ? String(detail.change) : '—',
    metrics: metricLabels.map((label, index) => metric(warnings[index], label, index === 1))
  }
}

const stateLabels = { safe: SAFE_LABEL, risk: '风险', triggered: '触发', regulated: '监管中', suspended: '停牌', terminated: '退市', delisting: '退市整理', 'not-applicable': '新股', unknown: '未知' }

function card(stock, summary) {
  const state = summary ? summary.state : 'unknown'
  const change = summary ? summary.change : '—'
  const changeValue = Number.parseFloat(change.replace('−', '-'))
  const badges = (summary && summary.badges || [{ key: state, state, label: stateLabels[state] }])
    .map(item => item.state === 'safe' || item.key === 'safe' ? { ...item, label: statusLabel(item.label) } : item)
  return {
    ...stock,
    ...(summary || {}),
    name: (summary && summary.name) || stock.name,
    state,
    label: state === 'risk' ? badges.map(item => item.label).join('、') : stateLabels[state],
    badges,
    change,
    changeClass: changeValue > 0 ? 'up' : changeValue < 0 ? 'down' : 'neutral',
    changeFontSize: Math.max(14, Math.min(24, Math.floor(24 * 7 / Math.max(7, String(change).length)))),
    metrics: summary ? summary.metrics : metricLabels.map(label => metric(null, label)),
    accessibility: [
      (summary && summary.name) || stock.name, stock.symbol, badges.map(item => item.label).join('、'), `当前涨跌 ${change}`,
      ...(summary ? summary.metrics.map(item => item.description || `${item.label} ${item.value}`) : [])
    ].join('，')
  }
}

module.exports = { LIMIT, entry, read, save, summarize, card }
