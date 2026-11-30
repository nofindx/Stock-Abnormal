const KEY = 'stockWatchlist'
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

function actionMenuPosition(window, point, navigationHeight = 0) {
  const viewportWidth = Number(window.windowWidth) || 375
  const viewportHeight = Number(window.windowHeight) || 667
  const scale = viewportWidth / 750
  const width = Math.min(420 * scale, viewportWidth - 24)
  const height = 104 * scale
  const upper = Math.max(12, navigationHeight + 8)
  const lower = Math.max(upper + height, Math.min(viewportHeight - 12, (window.safeArea?.bottom || viewportHeight) - 8))
  const x = Number.isFinite(point?.x) ? point.x : viewportWidth / 2
  const y = Number.isFinite(point?.y) ? point.y : upper + 100
  const top = y + 10 + height <= lower ? y + 10 : y - height - 10
  return {
    left: Math.max(12, Math.min(x - width / 2, viewportWidth - width - 12)),
    top: Math.max(upper, Math.min(top, lower - height)),
    width
  }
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
  const { monitoring, forecast, warnings, marketDataAvailable } = signals
  const unavailable = stale || !marketDataAvailable || forecast.summaryTone === 'unknown'
    || warnings.length !== 4 || warnings.some(warning => warning.tone === 'unknown')
  const currentRisk = warnings.some(warning => warning.tone === 'warning' || warning.tone === 'triggered')
  const risk = currentRisk || ['risk', 'warning', 'severe'].includes(forecast.summaryTone)
  // Prediction cards describe upward rules. A standalone ordinary 3-day touch
  // is not eligible; only severe monitoring admits that extra ordinary rule.
  const monitoringRecords = Array.isArray(detail.monitoringRecords) ? detail.monitoringRecords : []
  const severeMonitoring = [monitoring, ...monitoringRecords].some(record => record
    && record.active !== false && !record.confirmedPendingStart
    && ['severe-10d', 'severe-30d'].includes(record.riskTone))
  const triggered = !stale && marketDataAvailable && warnings.some((warning, index) => {
    if (warning.tone !== 'triggered' || (index === 0 && !severeMonitoring)) return false
    if (warning.upTriggered === true) return true
    if (index === 1) return Number(warning.up) >= Number(warning.countLimit) && Number(warning.countLimit) > 0
    return Number(warning.currentNumber) > 0 && warning.downTriggered !== true
  })
  const state = monitoring ? 'regulated' : triggered ? 'triggered' : !stale && marketDataAvailable && risk ? 'risk' : unavailable ? 'unknown' : 'safe'
  return {
    name: detail.name,
    state,
    triggered,
    change: Number.isFinite(Number.parseFloat(String(detail.change).replace('−', '-'))) ? String(detail.change) : '—',
    metrics: metricLabels.map((label, index) => metric(warnings[index], label, index === 1))
  }
}

const stateLabels = { safe: '安全', risk: '风险', triggered: '触发', regulated: '监管', unknown: '待更新' }

function card(stock, summary) {
  const state = summary ? summary.state : 'unknown'
  const change = summary ? summary.change : '—'
  const changeValue = Number.parseFloat(change.replace('−', '-'))
  return {
    ...stock,
    ...(summary || {}),
    name: (summary && summary.name) || stock.name,
    state,
    label: stateLabels[state],
    change,
    changeClass: changeValue > 0 ? 'up' : changeValue < 0 ? 'down' : 'neutral',
    metrics: summary ? summary.metrics : metricLabels.map(label => metric(null, label)),
    accessibility: [
      (summary && summary.name) || stock.name, stock.symbol, stateLabels[state], `当前涨跌 ${change}`,
      ...(summary ? summary.metrics.map(item => item.description || `${item.label} ${item.value}`) : [])
    ].join('，')
  }
}

module.exports = { LIMIT, entry, read, save, summarize, card, actionMenuPosition }
