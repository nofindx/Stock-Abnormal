// 单股查询页：基础行情与当前状态来自后端，未来假设输入在本地即时重算。
const { businessDateKey: stockBusinessDateKey, businessBoundaryKey, startBoundaryWatch, stopBoundaryWatch } = require('../../utils/business-boundary')
const { createRewardedAccess } = require('../../utils/rewarded-access')
const { client: adsConfig } = require('../../utils/ads-config')
const uiConfig = require('../../ui-config')
const { SAFE_LABEL, TOOL_DISCLAIMER, measurementText, statusLabel } = require('../../utils/tool-copy')
const { stockStatus, stockExplanation, tradingDescription, displayDate, isDelistingPeriod, monitoringRecordsContext } = require('../../utils/stock-status')
const { contentStyle } = require('../../utils/page-layout')
const { parseShareEntry } = require('../../utils/share-entry')
const { captureStockShare, shareMetadata, renderStockShare, saveStockShareImage } = require('../../utils/stock-share')
const { stockSaveSignature, renderCurrentStockSave } = require('../../utils/stock-save')
const watchlist = require('../../utils/watchlist')
const { HOME_PAGE, openStockDetail, backToStockSource } = require('../../utils/stock-navigation')
const { openDocument } = require('../../utils/document-navigation')
const { openBusinessPage, openMainPage } = require('../../utils/page-navigation')

const stockMemory = { boundary: '', views: new Map(), summaries: new Map() }

function formatSimulationDate(value) {
  const text = String(value == null ? '' : value).trim()
  const dateMatch = text.match(/^(\d{4})[\/-](\d{1,2})[\/-](\d{1,2})/)
  if (dateMatch) return `${dateMatch[1]}${String(dateMatch[2]).padStart(2, '0')}${String(dateMatch[3]).padStart(2, '0')}`
  const digits = text.replace(/[^\d]/g, '')
  if (digits.length >= 8) return digits.slice(0, 8)
  return text
}

function createInputRows(days, dates = []) {
  // 输入框保持为空；计算时空值按 0% 处理，用户修改时即时重算。
  return Array.from({ length: Number(days) }, (_, index) => ({
    day: `T+${index + 1}`,
    date: formatSimulationDate(dates[index] || '--'),
    stock: '', index: '', stockSelectAll: false, indexSelectAll: false,
    deviation10: '--', deviation30: '--', space: '--', deviationClass: ''
  }))
}

function simulationBaselineKey(code, detail, dates = []) {
  // The server hashes the published simulation inputs, thresholds and dates.
  // S1's close date and S2's live quote date can differ without a new basis.
  // Reusing those display dates would reset inputs during every S1 -> S2.
  if (detail.calculationBasisId) return JSON.stringify([code, detail.calculationBasisId])
  return JSON.stringify([code, detail.calculationBasisId || '', detail.tradeDate || '', dates[0] || ''])
}

function buildMatrixGroups(rows) {
  const fields = [
    { key: 'stock', label: '股票涨幅', editable: true },
    { key: 'index', label: '指数涨幅', editable: true },
    { key: 'deviation10', label: '10日偏离' },
    { key: 'deviation30', label: '30日偏离' },
    { key: 'space', label: '距最近阈值' }
  ]
  const groups = []
  for (let start = 0; start < rows.length; start += 5) {
    const columns = Array.from({ length: 5 }, (_, offset) => {
      const rowIndex = start + offset
      const item = rows[rowIndex]
      return { day: item ? item.day : `T+${rowIndex + 1}`, date: item ? item.date : '--', rowIndex, placeholder: !item }
    })
    groups.push({
      groupKey: start,
      columns,
      countClass: `matrix-count-${columns.length}`,
      rows: fields.map(field => ({
        key: field.key,
        label: field.label,
        editable: Boolean(field.editable),
        values: columns.map(column => ({
          value: rows[column.rowIndex] ? rows[column.rowIndex][field.key] : '',
          placeholder: column.placeholder,
          className: rows[column.rowIndex]
            ? (rows[column.rowIndex][`${field.key}Class`] || rows[column.rowIndex].deviationClass || '')
            : '',
          selectionStart: rows[column.rowIndex] && rows[column.rowIndex][`${field.key}SelectAll`] ? 0 : -1,
          selectionEnd: rows[column.rowIndex] && rows[column.rowIndex][`${field.key}SelectAll`]
            ? String(rows[column.rowIndex][field.key] == null ? '' : rows[column.rowIndex][field.key]).length
            : -1,
          rowIndex: column.rowIndex,
          field: field.key,
          editable: Boolean(field.editable) && !column.placeholder
        }))
      }))
    })
  }
  return groups
}

function parsePercent(value) {
  if (value == null || String(value).trim() === '') return null
  const parsed = Number.parseFloat(String(value).replace('%', ''))
  return Number.isFinite(parsed) ? parsed : null
}

function simulationInputValue(value) {
  const text = String(value == null ? '' : value).trim()
  if (!text) return 0
  return parsePercent(value)
}

function changeClass(value) {
  const text = String(value == null ? '' : value).trim()
  if (!text || text === '--') return 'neutral'
  return text[0] === '-' ? 'down' : 'up'
}

function formatUpdatedAt(value) {
  const text = String(value == null ? '' : value).trim()
  if (!text) return ''
  if (/^\d{8}$/.test(text)) return `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6)} 15:00`
  return text.replace('T', ' ').replace(/\.\d+(Z)?$/, '').slice(0, 19)
}

function formatMonthDay(value) {
  const text = String(value == null ? '' : value).trim()
  const digits = text.replace(/[^\d]/g, '')
  if (digits.length >= 8) return digits.slice(0, 8)
  const match = text.match(/^(\d{1,2})[/-](\d{1,2})$/)
  if (match) return `${String(match[1]).padStart(2, '0')}/${String(match[2]).padStart(2, '0')}`
  return '--/--'
}

function monitoringRuleLabel(monitoring = {}) {
  const explicit = String(monitoring.ruleText || monitoring.monitorReason || '').trim()
  const clean = text => text.replace(/(^|[；;]\s*)(?:公告认定|公告提示|公告依据)\s*[:：]\s*/g, '$1')
  if (explicit) return clean(explicit)
  const tone = String(monitoring.riskTone || '').trim()
  const bases = (Array.isArray(monitoring.recognitionBasis) ? monitoring.recognitionBasis : []).map(item => String(item.text || '').trim()).filter(Boolean)
  if (bases.length) return bases.map(clean).join('；')
  if (tone === 'severe-10d') return String(monitoring.monitorType || '').includes('同向') ? '同向严重异动，以公告为准' : '10日严重异动，以公告为准'
  if (tone === 'severe-30d') return '30日严重异动，以公告为准'
  if (tone === 'delisting-warning') return isDelistingPeriod(monitoring) ? '股票进入退市整理期' : '退市整理相关风险提示，以公告为准'
  if (tone === 'ordinary') return '交易所将对该证券的异常交易行为进行进一步从严认定'
  const type = String(monitoring.monitorType || '').trim()
  return type || '重点监管'
}

function dateKey(value) {
  return String(value == null ? '' : value).replace(/[^\d]/g, '').slice(0, 8)
}

function monitoringStartKey(item = {}, asOf = '') {
  const raw = String(item.monitorStartDate || item.monitorStart || '').trim()
  const full = dateKey(raw)
  if (full.length === 8) return full
  const short = raw.match(/^(\d{1,2})[/-](\d{1,2})$/)
  return short && String(asOf).length >= 4
    ? `${String(asOf).slice(0, 4)}${String(short[1]).padStart(2, '0')}${String(short[2]).padStart(2, '0')}`
    : ''
}

function monitoringEndKey(item = {}, asOf = '') {
  const dates = (item.monitorDates || []).map(dateKey).filter(value => value.length === 8).sort()
  const raw = String(item.monitorEndDate || item.monitorEnd || dates[dates.length - 1] || '').trim()
  const full = dateKey(raw)
  if (full.length === 8) return full
  const short = raw.match(/^(\d{1,2})[/-](\d{1,2})$/)
  return short && String(asOf).length >= 4
    ? `${String(asOf).slice(0, 4)}${String(short[1]).padStart(2, '0')}${String(short[2]).padStart(2, '0')}`
    : ''
}

function localTodayKey() {
  return stockBusinessDateKey()
}

function remainingMonitoringDays(monitoring = {}, today = localTodayKey()) {
  const end = dateKey(monitoring.monitorEndDate || monitoring.monitorEnd || (monitoring.monitorDates || []).slice().sort().at(-1))
  const current = dateKey(today)
  if (!/^\d{8}$/.test(end) || !/^\d{8}$/.test(current)) return '--'
  const stamp = key => Date.UTC(Number(key.slice(0,4)),Number(key.slice(4,6))-1,Number(key.slice(6,8)))
  return String(Math.max(0,Math.round((stamp(end)-stamp(current))/86400000))).padStart(2,'0')

}

function formatMonitoringSummary(monitoring, today = localTodayKey()) {
  if (!monitoring || (monitoring.active === false && !monitoring.confirmedPendingStart)) return null
  const dates = (monitoring.monitorDates || []).slice().sort()
  const start = monitoring.monitorStartDate || monitoring.monitorStart || dates[0]
  const end = monitoring.monitorEndDate || monitoring.monitorEnd || dates[dates.length - 1]
  return {
    key: monitoring.monitorKey || monitoring.sourceId || [monitoring.riskTone, start, end, monitoring.title, monitoring.ruleText].join('|'),
    pendingStart: Boolean(monitoring.confirmedPendingStart),
    dateText: `${displayDate(start) || formatMonthDay(start)} ～ ${displayDate(end) || formatMonthDay(end)}`,
    title: monitoring.confirmedPendingStart ? '待进入监管期' : '',
    periodLabel: isDelistingPeriod(monitoring) ? '整理期' : '监管日期',
    basisLabel: '公告提示',
    badgeText: monitoring.confirmedPendingStart ? '将进入重点监控' : isDelistingPeriod(monitoring) ? '退市整理期' : monitoring.riskTone === 'delisting-warning' ? '退市风险提示' : monitoring.riskTone === 'ordinary' ? '一般异动' : '已被重点监管',
    ruleText: monitoringRuleLabel(monitoring),
    remainingText: remainingMonitoringDays(monitoring, today),
    remainingUnit: '天'
  }
}

function isDelistingMonitoring(item = {}) {
  return String(item.riskTone || '') === 'delisting-warning'
    || /退市整理|退市倒计时/.test(`${item.monitorType || ''} ${item.ruleText || ''} ${item.monitorReason || ''}`)
}

function monitoringPriority(item = {}) {
  if (isDelistingMonitoring(item)) return 5
  return { 'severe-30d': 4, 'severe-10d': 3, ordinary: 1 }[String(item.riskTone || '')] || 0
}

function findStockMonitoring(items = [], tsCode = '', asOfDate = '') {
  const code = String(tsCode || '').split('.')[0]
  const asOf = dateKey(asOfDate)
  return (items || [])
    .filter(item => {
      if (!item || item.active === false || String(item.ts_code || item.symbol || '').split('.')[0] !== code) return false
      const start = monitoringStartKey(item, asOf)
      const end = monitoringEndKey(item, asOf)
      return !asOf || ((!start || start <= asOf) && (!end || end >= asOf))
    })
    .sort((left, right) => monitoringPriority(right) - monitoringPriority(left) || String(right.monitorEndDate || '').localeCompare(String(left.monitorEndDate || '')))[0] || null
}

function selectStockMonitoring(detailMonitoring, snapshotItems = [], tsCode = '', fallbackSymbol = '', asOfDate = '') {
  const stockCode = String(tsCode || '')
  const stockSymbol = stockCode.split('.')[0]
  const facts = detailMonitoring
    ? [{ ...detailMonitoring, ts_code: detailMonitoring.ts_code || stockCode }]
    : []
  const matchingSnapshotFacts = (snapshotItems || [])
    .filter(item => item && String(item.ts_code || item.symbol || '').split('.')[0] === stockSymbol)
  return findStockMonitoring([...facts, ...matchingSnapshotFacts].map(item => ({
    ...item,
    ts_code: item.ts_code || stockCode,
    symbol: item.symbol || fallbackSymbol
  })), stockCode, asOfDate)
}

function normalizeTradeDate(value) {
  return String(value || '').replace(/[^\d]/g, '').slice(0, 8)
}

const WARNING_RULE_KEYS = {
  '3 日偏离': 'ordinary_3d',
  '10 日同向': 'same_direction_10d',
  '10 日偏离': 'severe_10d',
  '30 日偏离': 'severe_30d'
}

function assessNextDayRules(rules = [], monitoringActive = false) {
  const candidates = rules.filter(item => item && WARNING_RULE_KEYS_BY_KEY.has(String(item.ruleKey || '')))
  const ruleKeys = new Set(candidates.map(item => String(item.ruleKey)))
  if (!ruleKeys.size) return { text: SAFE_LABEL, tone: 'safe', rules: [] }

  const severeKeys = new Set(['same_direction_10d', 'severe_10d', 'severe_30d'])
  const warningKeys = new Set(['ordinary_3d'])
  // 规则级别由指标本身决定，监管状态不改变 3 日普通异动的级别。
  // 若同时有严重候选，摘要优先列严重规则；否则列普通 3 日候选。
  if (Array.from(ruleKeys).some(key => severeKeys.has(key))) {
    return { text: '存在异动风险', tone: 'risk', rules: candidates.filter(item => severeKeys.has(String(item.ruleKey))) }
  }
  return { text: '存在警告风险', tone: 'warning', rules: candidates.filter(item => warningKeys.has(String(item.ruleKey))) }
}

const WARNING_RULE_KEYS_BY_KEY = new Set(Object.values(WARNING_RULE_KEYS))

function formatRuleThreshold(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return ''
  return Number.isInteger(number) ? String(number) : number.toFixed(2)
}

function currentSevereRuleTexts(warnings = []) {
  const texts = []
  warnings.forEach(item => {
    const title = String(item && item.title || '')
    if (title === '10 日同向') {
      const match = String(item.target || '').match(/(\d+(?:\.\d+)?)\s*次/)
      const threshold = match ? Number(match[1]) : 0
      const up = Number(item.up || 0)
      const down = Number(item.down || 0)
      const isUp = up >= down
      const count = isUp ? up : down
      if (threshold > 0 && (item.upTriggered || item.downTriggered || count >= threshold)) {
        texts.push(`连续10个交易日内出现${threshold}次${isUp ? '上涨' : '下跌'}同向异常波动`)
      }
      return
    }
    if (title !== '10 日偏离' && title !== '30 日偏离') return
    const window = title.startsWith('30') ? 30 : 10
    const directions = []
    if (item.upTriggered) directions.push({ label: '涨幅', value: item.upThreshold })
    if (item.downTriggered) directions.push({ label: '跌幅', value: Math.abs(Number(item.downThreshold)) })
    directions.forEach(direction => {
      const threshold = formatRuleThreshold(direction.value)
      if (threshold) texts.push(`连续${window}个交易日内收盘价${direction.label}偏离值累计达到 ${direction.label === '涨幅' ? '+' : '-'}${threshold}%`)
    })
  })
  return [...new Set(texts)]
}

function buildNextDayForecast(forecast = {}, monitoringActive = false, currentSevereRules = [], currentTradeDate = '', ruleFactsStatus = '', marketDataAvailable = true) {
  const applicability = forecast.ruleApplicability || {}
  if (applicability.applicable === false) {
    return { line: '', text: applicability.message || '新股无涨跌幅限制期间，四项预警暂不适用',
      summaryStatus: '暂不适用', summaryTone: 'unknown' }
  }
  const candidates = Array.isArray(forecast.rules) ? forecast.rules : []
  const assessment = assessNextDayRules(candidates, monitoringActive)
  const ruleText = [...new Set(assessment.rules.map(item => measurementText(item.rule).trim()).filter(Boolean))].join('；')
  const unavailable = () => ({
    line: '',
    text: '次日测算暂不可用',
    summaryStatus: '未知状态',
    summaryTone: 'unknown'
  })
  if (['pending_verification', 'partial', 'unavailable', 'not_configured', 'unknown'].includes(String(ruleFactsStatus || ''))) {
    return unavailable()
  }
  // A forecast candidate cannot be presented as safe when the detail payload
  // explicitly says the market window is incomplete/unavailable. Keep the
  // unknown state visible until the backend publishes a complete result.
  if (marketDataAvailable === false) return unavailable()
  if (typeof forecast.available !== 'boolean') return unavailable()
  const tradeDate = normalizeTradeDate(forecast.baseTradeDate)
  const nextTradeDate = normalizeTradeDate(forecast.targetTradeDate)
  const currentDate = normalizeTradeDate(currentTradeDate)
  if (!tradeDate || !nextTradeDate || nextTradeDate <= tradeDate) return unavailable()
  if (currentDate && nextTradeDate < currentDate) return unavailable()
  if (!currentDate && currentSevereRules.length) return unavailable()
  // Current severe metrics may include a live quote. Keep that state only while
  // the forecast target is still a future session; once target day arrives,
  // the target-day forecast decides the banner regardless of the old trigger.
  const currentSevereIsForFutureSession = Boolean(currentDate && nextTradeDate > currentDate)
  if (currentSevereIsForFutureSession && currentSevereRules.length) {
    const futureLine = forecast.available && nextTradeDate
      ? `次日测算（按 ${tradeDate} 收盘数据测算 ${nextTradeDate}）`
      : '次日测算'
    const futureUnavailable = !forecast.available || !nextTradeDate || candidates.some(item => !String(item.rule || '').trim())
    const futureText = futureUnavailable
      ? '次日测算暂不可用'
      : assessment.tone === 'safe'
        ? '未发现下一交易日可达到阈值的规则'
        : `次日可能达到阈值：${ruleText}`
    return {
      line: `按 ${tradeDate} 收盘数据测算`,
      text: `已触发：${currentSevereRules.join('；')}`,
      notice: '将进入重点监控池，具体以官方公告为准。',
      futureLine,
      futureText,
      summaryStatus: '当日已触发严重异动',
      summaryTone: 'risk',
      currentTriggered: true
    }
  }
  if (!forecast.available || !nextTradeDate) return unavailable()
  const line = `按 ${tradeDate} 收盘数据测算 ${nextTradeDate}`
  if (candidates.some(item => !String(item.rule || '').trim())) return unavailable()
  const text = assessment.tone === 'safe'
    ? '未发现下一交易日可达到阈值的规则'
    : `次日可能达到阈值：${ruleText}`
  return {
    line,
    text,
    summaryStatus: assessment.text,
    summaryTone: assessment.tone
  }
}

function tradingBanner(state = {}) {
  const label = { suspended: '停牌', terminated: '终止上市', unknown: '交易状态未知' }[state.tradingState]
  return label ? { label, reason: state.tradingStateReason || '' } : null
}

function summaryStatus(detail) {
  const monitoringActive = Boolean(detail && detail.monitoring && detail.monitoring.active !== false)
  const ruleFactsStatus = detail && detail.dataQuality && detail.dataQuality.ruleFacts && detail.dataQuality.ruleFacts.status
  const marketDataAvailable = (
    (!detail || !detail.stockState || detail.stockState.dataAvailable !== false)
    && (!detail || !detail.dataQuality || detail.dataQuality.isComplete !== false)
  )
  const assessment = buildNextDayForecast(detail && detail.nextDayForecast || {}, monitoringActive, [], '', ruleFactsStatus, marketDataAvailable)
  return { text: assessment.summaryStatus, tone: assessment.summaryTone }
}

function cumulativeReturn(values) {
  return values.reduce((total, value) => (1 + total / 100) * (1 + value / 100) * 100 - 100, 0)
}

function bestDeviation(stockValues, indexValues, maxWindow) {
  // 模拟仅比较上涨阈值：枚举以模拟日为终点的连续区间，取最大偏离。
  if (!Array.isArray(stockValues) || !Array.isArray(indexValues)
    || stockValues.length !== indexValues.length
    || !stockValues.every(value => Number.isFinite(value) && value > -100)
    || !indexValues.every(value => Number.isFinite(value) && value > -100)) {
    return { value: null, window: null }
  }
  const upperLimit = maxWindow
  const count = Math.min(maxWindow, stockValues.length, indexValues.length)
  const stocks = stockValues.slice(-count)
  const indexes = indexValues.slice(-count)
  const upper = Math.min(upperLimit, stocks.length, indexes.length)
  const lower = 1
  if (upper < lower) return { value: null, window: null }
  const results = []
  for (let window = lower; window <= upper; window += 1) {
    results.push({
      value: cumulativeReturn(stocks.slice(-window)) - cumulativeReturn(indexes.slice(-window)),
      window
    })
  }
  if (results.some(item => !Number.isFinite(item.value))) return { value: null, window: null }
  results.sort((left, right) => right.value - left.value || left.window - right.window)
  return results[0]
}

function additionalRiseToThreshold(stockValues, indexValues, maxWindow, threshold) {
  if (!Number.isFinite(threshold) || threshold <= 0 || !Number.isInteger(maxWindow) || maxWindow <= 0
    || !Array.isArray(stockValues) || !Array.isArray(indexValues)
    || !stockValues.length || stockValues.length !== indexValues.length
    || !stockValues.every(value => Number.isFinite(value) && value > -100)
    || !indexValues.every(value => Number.isFinite(value) && value > -100)) return null
  const candidates = []
  // 在该模拟日的价格上额外上涨，影响所有以该日为终点的区间；指数不变。
  // Δ股价涨幅 = (阈值 - 区间偏离值) / 区间股票累计价格因子。
  // 最大偏离区间不一定是最先触及阈值的区间，必须逐个反算。
  for (let window = 1; window <= Math.min(maxWindow, stockValues.length); window += 1) {
    const stockReturn = cumulativeReturn(stockValues.slice(-window))
    const indexReturn = cumulativeReturn(indexValues.slice(-window))
    const factor = 1 + stockReturn / 100
    const required = (threshold - (stockReturn - indexReturn)) / factor
    if (!Number.isFinite(required) || !Number.isFinite(factor) || factor <= 0) return null
    candidates.push(required)
  }
  return Math.min(...candidates)
}

function nearestUpwardThreshold(metrics) {
  const configured = metrics.filter(item => Number.isFinite(item.up) && item.up > 0)
  if (!configured.length) return '--'
  if (configured.some(item => Number.isFinite(item.deviation) && item.deviation >= item.up)) return '已触发'
  // An unavailable configured window may be the nearest one. Do not silently
  // drop it and present the other window as a complete minimum.
  if (configured.some(item => !Number.isFinite(item.deviation))) return '--'
  // 正式重置生效日偏离固定为0，当日没有可反算的价格触发边界。
  const eligible = configured.filter(item => !item.resetEffective)
  if (!eligible.length || eligible.some(item => !Number.isFinite(item.requiredRise))) return '--'
  const distance = Math.min(...eligible.map(item => item.requiredRise))
  if (distance <= 0) return '已触发'
  return distance < 0.005 ? '<0.01%' : `${distance.toFixed(2)}%`
}

function calculateSimulationRows(rows, detail) {
  const applicability = (detail && detail.simulationApplicability) || {}
  if (applicability.applicable === false || applicability.applicable === null) {
    const text = applicability.applicable === false ? '暂不适用' : '--'
    return rows.map(row => ({ ...row, deviation10: text, deviation30: text,
      space: text, deviation10Window: null, deviation30Window: null,
      deviation10Class: '', deviation30Class: '', deviationClass: '' }))
  }
  const base = (detail && detail.simulationBase) || { stock: [], index: [] }
  const thresholds = (detail && detail.simulationThresholds) || {}
  const stockBase = Array.isArray(base.stock) ? base.stock : []
  const indexBase = Array.isArray(base.index) ? base.index : []
  let complete = true
  return rows.map((row, rowIndex) => {
    const stockValue = simulationInputValue(row.stock)
    const indexValue = simulationInputValue(row.index)
    if (stockValue == null || indexValue == null || stockValue <= -100 || indexValue <= -100) complete = false
    if (!complete) {
      return { ...row, deviation10: '--', deviation30: '--', space: '--', deviation10Window: null, deviation30Window: null, deviationClass: '' }
    }
    const metricForWindow = window => {
      const unavailable = { value: null, window: null }
      const fromVectors = (stocks, indexes) => ({
        ...bestDeviation(stocks, indexes, window),
        requiredRise: additionalRiseToThreshold(stocks, indexes, window, parsePercent(thresholds[String(window)] && thresholds[String(window)].up))
      })
      if (detail && ((detail.dataQuality || {}).isComplete === false
        || (detail.stockState || {}).marketDataState === 'unavailable')) return unavailable
      const key = String(window)
      const hasWindowBase = base.stockByWindow && Object.prototype.hasOwnProperty.call(base.stockByWindow, key)
        || base.indexByWindow && Object.prototype.hasOwnProperty.call(base.indexByWindow, key)
      if (hasWindowBase && (!Array.isArray(base.stockByWindow && base.stockByWindow[key])
        || !Array.isArray(base.indexByWindow && base.indexByWindow[key]))) return unavailable
      const stockWindowBase = base.stockByWindow && Array.isArray(base.stockByWindow[String(window)])
        ? base.stockByWindow[String(window)] : stockBase
      const indexWindowBase = base.indexByWindow && Array.isArray(base.indexByWindow[String(window)])
        ? base.indexByWindow[String(window)] : indexBase
      if (!stockWindowBase.length || stockWindowBase.length !== indexWindowBase.length
        || !stockWindowBase.every(value => Number.isFinite(value) && value > -100)
        || !indexWindowBase.every(value => Number.isFinite(value) && value > -100)) return unavailable
      const simulatedRows = rows.slice(0, rowIndex + 1)
      const historyDates = base.datesByWindow && base.datesByWindow[key]
      const resetDates = base.resetDatesByWindow && base.resetDatesByWindow[key]
      if (Array.isArray(historyDates)) {
        const dates = historyDates.map(dateKey).concat(simulatedRows.map(item => dateKey(item.date)))
        if (historyDates.length !== stockWindowBase.length
          || dates.some((value, i) => !/^\d{8}$/.test(value) || i > 0 && value <= dates[i - 1])) return unavailable
        const targetDate = dates[dates.length - 1]
        const effectiveReset = (Array.isArray(resetDates) ? resetDates : []).map(dateKey)
          .filter(value => value && value <= targetDate).sort().pop() || ''
        if (effectiveReset === targetDate) return { value: 0, window: 0, resetEffective: true }
        const stocks = stockWindowBase.concat(simulatedRows.map(item => simulationInputValue(item.stock)))
        const indexes = indexWindowBase.concat(simulatedRows.map(item => simulationInputValue(item.index)))
        const keep = dates.map((value, i) => !effectiveReset || value >= effectiveReset ? i : -1).filter(i => i >= 0)
        return fromVectors(keep.map(i => stocks[i]), keep.map(i => indexes[i]))
      }
      if (Array.isArray(resetDates) && resetDates.length) return unavailable
      return fromVectors(
        stockWindowBase.concat(rows.slice(0, rowIndex + 1).map(item => simulationInputValue(item.stock))),
        indexWindowBase.concat(rows.slice(0, rowIndex + 1).map(item => simulationInputValue(item.index)))
      )
    }
    const metric10 = metricForWindow(10)
    const metric30 = metricForWindow(30)
    const deviation10 = metric10.value
    const deviation30 = metric30.value
    const display = value => value == null ? '--' : `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`
    // 旧接口仍携带 down 字段，仅供正式预警兼容；模拟不读取下跌阈值。
    const upwardMetrics = [
      { deviation: deviation10, requiredRise: metric10.requiredRise, resetEffective: metric10.resetEffective, up: parsePercent(thresholds['10'] && thresholds['10'].up) },
      { deviation: deviation30, requiredRise: metric30.requiredRise, resetEffective: metric30.resetEffective, up: parsePercent(thresholds['30'] && thresholds['30'].up) }
    ]
    const thresholdDistance = nearestUpwardThreshold(upwardMetrics)
    const currentDeviation = deviation10 == null ? (deviation30 == null ? 0 : deviation30) : deviation10
    const deviationClass = value => value == null ? '' : value > 0 ? 'risk' : value < 0 ? 'safe' : ''
    return {
      ...row,
      deviation10: display(deviation10),
      deviation30: display(deviation30),
      space: thresholdDistance,
      deviation10Window: metric10.window,
      deviation30Window: metric30.window,
      deviation10Class: deviationClass(deviation10),
      deviation30Class: deviationClass(deviation30),
      deviationClass: deviationClass(currentDeviation)
    }
  })
}

function presentAlerts(alerts = []) {
  return alerts.map((item) => {
    const detail = String(item.detail || '')
    const currentText = detail.split(/，阈值|,\s*阈值/)[0].replace(/^当前\s*/, '') || '数据不足'
    return {
      ...item,
      currentText,
      remainingText: item.forecast || '数据不足'
    }
  })
}

function presentWarnings(warnings = [], options = {}) {
  const colors = { base: '#B9D6F2', warning: '#F5C542', severe: '#D94A45', unknown: '#DCEBFA' }
  const forecastRules = options.nextDayRules || []
  const nextDayRuleKeys = new Set(forecastRules.map(item => String(item && item.ruleKey || '').trim()).filter(Boolean))
  const order = { '3 日偏离': 0, '10 日同向': 1, '10 日偏离': 2, '30 日偏离': 3 }
  const ruleKeyForTitle = title => ({
    '3 日偏离': 'ordinary_3d',
    '10 日同向': 'same_direction_10d',
    '10 日偏离': 'severe_10d',
    '30 日偏离': 'severe_30d'
  })[title] || ''
  const displayTone = (title, currentRisk, hasValue) => {
    const ruleKey = ruleKeyForTitle(title)
    if (currentRisk || nextDayRuleKeys.has(ruleKey)) return ruleKey === 'ordinary_3d' ? 'warning' : 'severe'
    return hasValue ? 'base' : 'unknown'
  }
  const presented = warnings.map((item) => {
    if (item.availability === 'not_applicable' || (item.applicability || {}).applicable === null) {
      const text = item.availability === 'not_applicable' ? '暂不适用' : '暂不可用'
      const explanation = (item.applicability || {}).message || (item.availability === 'not_applicable'
        ? '新股无涨跌幅限制期间' : '规则适用性暂不可用')
      return { ...item, currentText: text, currentNumber: text, currentUnit: '',
        currentFontSize: 22, remainingText: explanation,
        target: explanation, ringText: '—', ringValueClass: '',
        progress: 0, tone: 'unknown', labelTone: 'unknown', toneColor: colors.unknown, valueClass: '' }
    }
    if (item.title === '10 日同向') {
      if (item.availability === 'unavailable' || item.exact_count === null) {
        const events = Array.isArray(item.pendingEvents) ? item.pendingEvents : []
        const eventDate = events.length === 1 ? dateKey(events[0].eventDate) : ''
        const eventDay = eventDate ? `${eventDate.slice(4, 6)}-${eventDate.slice(6, 8)}` : ''
        const reasons = item.reasons || []
        const reason = reasons.includes('ANNOUNCEMENT_COVERAGE_UNAVAILABLE') ? '公告采集覆盖不完整'
          : reasons.includes('ANNOUNCEMENT_BODY_UNVERIFIED') ? '公告正文待核验'
            : eventDay ? `${eventDay} 公告方向待核验`
              : reasons.includes('ANNOUNCEMENT_DIRECTION_UNAVAILABLE') ? '公告方向待核验' : '公告覆盖或方向待核验'
        return { ...item, currentText: '待核验', currentNumber: '待核验', currentUnit: '', currentFontSize: 22, target: reason, remainingText: reason, ringText: '--', ringValueClass: '', progress: 0, tone: 'unknown', labelTone: 'unknown', toneColor: colors.unknown, valueClass: '' }
      }
      const up = Number(item.up || 0)
      const match = String(item.target || '').match(/(\d+(?:\.\d+)?)\s*次/)
      const limit = match ? Number(match[1]) : 0
      const down = Number(item.down || 0)
      const isUp = up >= down
      const count = isUp ? up : down
      const pending = Array.isArray(item.pendingEvents) && item.pendingEvents.length > 0
      const progress = limit > 0 ? Math.min(100, count / limit * 100) : 0
      const tone = limit <= 0 ? 'unknown' : progress >= 100 ? 'triggered' : progress >= 66.6667 ? 'warning' : 'safe'
      const currentRisk = tone === 'triggered' || tone === 'warning'
      const labelTone = displayTone(item.title, currentRisk, limit > 0)
      const direction = count ? (isUp ? 'up' : 'down') : ''
      const unit = direction ? (isUp ? '次上涨' : '次下跌') : '次'
      const ringTone = labelTone === 'warning' || labelTone === 'severe' ? labelTone : tone === 'unknown' ? 'unknown' : 'base'
      return { ...item, count, countLimit: limit, countDirection: direction, currentText: `${count}${unit}`, currentNumber: String(count), currentUnit: unit, currentFontSize: 20, target: `阈值 ${limit}次${pending ? ' · 待核验' : ''}`, remainingText: pending ? '存在待核验公告' : (tone === 'triggered' ? '已触及' : `还差 ${Math.max(0, limit - count)} 次`), ringText: pending ? '待核验' : (tone === 'triggered' ? '已触及' : tone === 'unknown' ? '--' : `${Math.max(0, limit - count)}次`), ringValueClass: 'metric-ring-value-count', progress: Number(progress.toFixed(2)), tone: pending ? 'unknown' : tone, labelTone: pending ? 'unknown' : ringTone, toneColor: colors[pending ? 'unknown' : ringTone], valueClass: 'metric-current-count' }
    }
    const rawValue = String(item.value || '').replace('%', '')
    const value = Number.parseFloat(rawValue)
    const downValue = Number.parseFloat(String(item.downValue || '').replace('%', ''))
    if (!Number.isFinite(value) && !Number.isFinite(downValue)) {
      const labelTone = displayTone(item.title, false, false)
      return { ...item, currentText: '数据不足', currentNumber: '数据不足', currentUnit: '', currentFontSize: 22, remainingText: '暂不可判定', ringText: '--', ringValueClass: '', progress: 0, tone: 'unknown', labelTone, toneColor: colors[labelTone], valueClass: '' }
    }
    const thresholds = String(item.target || '').match(/[+-]?\d+(?:\.\d+)?/g) || []
    const up = Number.isFinite(Number(item.upThreshold)) ? Math.abs(Number(item.upThreshold)) : Math.abs(Number(thresholds[0] || 0))
    const downThreshold = Number.isFinite(Number(item.downThreshold)) ? Math.abs(Number(item.downThreshold)) : Math.abs(Number(thresholds[1] || 0))
    const upProgress = up > 0 && Number.isFinite(value) ? Math.max(0, value) / up * 100 : 0
    const downProgress = downThreshold > 0 && Number.isFinite(downValue) ? Math.max(0, Math.abs(Math.min(0, downValue))) / downThreshold * 100 : 0
    const progress = Math.min(100, Math.max(upProgress, downProgress))
    const triggered = Boolean(item.upTriggered || item.downTriggered)
    const tone = item.title === '3 日偏离'
      ? (triggered ? 'triggered' : progress >= 66.6667 ? 'warning' : 'safe')
      : (triggered ? 'triggered' : 'safe')
    // The current displayed deviation is selected from current market data,
    // never from the direction of a next-day forecast candidate. Match the
    // ring's progress rule so the value, threshold, and ring describe the same side.
    const useUp = upProgress >= downProgress
    const actual = useUp
      ? (Number.isFinite(value) ? value : downValue)
      : (Number.isFinite(downValue) ? downValue : value)
    const positive = Number.isFinite(actual) && actual >= 0
    const selectedThreshold = positive ? up : downThreshold
    const actualText = Number.isFinite(actual) ? `${actual >= 0 ? '+' : ''}${actual.toFixed(2)}%` : '--'
    const remaining = Math.max(0, selectedThreshold - Math.abs(Number.isFinite(actual) ? actual : 0))
    const currentRisk = tone === 'triggered' || tone === 'warning'
    const labelTone = displayTone(item.title, currentRisk, Number.isFinite(actual))
    const ringTone = labelTone === 'warning' || labelTone === 'severe' ? labelTone : 'base'
    const numberText = actualText.endsWith('%') ? actualText.slice(0, -1) : actualText
    const currentFontSize = numberText.length >= 8 ? 21 : numberText.length >= 7 ? 24 : numberText.length >= 6 ? 27 : 30
    return { ...item, currentText: actualText, currentNumber: numberText, currentUnit: '%', currentFontSize, target: `阈值 ${positive ? '+' : '-'}${selectedThreshold}%`, remainingText: tone === 'triggered' ? '已触及' : `还差 ${remaining.toFixed(2)}%`, ringText: tone === 'triggered' ? '已触及' : `${remaining.toFixed(2)}%`, ringValueClass: 'metric-ring-value-percent', progress: Number(progress.toFixed(2)), tone, labelTone: ringTone, toneColor: colors[ringTone], valueClass: '' }
  }).sort((left, right) => (order[left.title] ?? 99) - (order[right.title] ?? 99))
  if (!options.forceUnknown) return presented
  return presented.map(item => item.availability === 'not_applicable' ? item : ({
    ...item,
    target: /待核验/.test(String(item.target || '')) ? item.target : `${item.target} · 待核验`,
    remainingText: '存在待核验公告',
    ringText: '待核验',
    progress: 0,
    tone: 'unknown',
    labelTone: 'unknown',
    toneColor: colors.unknown
  }))
}

function presentStockSignals(detail, stock, monitorItems = []) {
  const stockCode = detail.ts_code || stock.ts_code
  const monitoringDate = stockBusinessDateKey()
  const monitoringContext = monitoringRecordsContext({ ...detail, ts_code: stockCode, monitoringRecords: Array.isArray(detail.monitoringRecords) ? detail.monitoringRecords : [selectStockMonitoring(
    detail.monitoring, Array.isArray(detail.monitoringFacts) ? detail.monitoringFacts : monitorItems,
    stockCode, detail.symbol || stock.symbol, monitoringDate
  )].filter(Boolean) }, {}, true)
  const records = monitoringContext.records
  const monitoring = records.find(item => item.active !== false && !item.confirmedPendingStart) || null
  // Severe periods take display precedence over ordinary periods. Keep all
  // records in the payload/status policy so no valid fact is deleted.
  const activeSevere = records.filter(item => item.active !== false && !item.confirmedPendingStart
    && ['severe-10d', 'severe-30d'].includes(item.riskTone))
  const summaryRecords = activeSevere.length ? records.filter(item => item.riskTone !== 'ordinary') : records
  const monitoringSummaries = summaryRecords.map(item => formatMonitoringSummary({
    ...item, ts_code: item.ts_code || stockCode, symbol: item.symbol || detail.symbol || stock.symbol
  }, monitoringDate)).filter(Boolean)
  const detailWithMonitoring = { ...detail, monitoring, monitoringRecords: records,
    monitoringStatus: monitoring ? 'active' : 'none',
    monitoringStatusDisplay: monitoring ? '监管中' : '' }
  const ruleFactsStatus = String((detailWithMonitoring.dataQuality && detailWithMonitoring.dataQuality.ruleFacts || {}).status || 'unknown')
  const marketDataAvailable = (
    (!detailWithMonitoring.stockState || detailWithMonitoring.stockState.marketDataState !== 'unavailable')
    && (!detailWithMonitoring.dataQuality || detailWithMonitoring.dataQuality.isComplete !== false)
  )
  const warnings = presentWarnings(detailWithMonitoring.warnings, {
    nextDayRules: detailWithMonitoring.nextDayForecast && detailWithMonitoring.nextDayForecast.available
      ? (detailWithMonitoring.nextDayForecast.rules || [])
      : [],
    // A single fact/count gap must not invalidate other complete metrics.
    forceUnknown: detailWithMonitoring.stockState?.marketDataState === 'unavailable'
      || (!detailWithMonitoring.stockState?.marketDataState && detailWithMonitoring.dataQuality?.isComplete === false)
  })
  const currentSevereRules = currentSevereRuleTexts(detailWithMonitoring.warnings || [])
  // Monitoring facts describe regulatory status, not a current-session
  // trigger.  Current severe rules must come only from today's four
  // calculated warnings; otherwise a monitoring period that starts on the
  // next trading day is incorrectly shown as "当日已触发".
  const forecast = buildNextDayForecast(
    detailWithMonitoring.nextDayForecast || {},
    Boolean(monitoring),
    currentSevereRules,
    detailWithMonitoring.tradeDate,
    ruleFactsStatus,
    marketDataAvailable
  )
  if ((detailWithMonitoring.ruleApplicability || {}).applicable === false) {
    forecast.summaryStatus = '暂不适用'
    forecast.summaryTone = 'unknown'
    forecast.notice = detailWithMonitoring.ruleApplicability.message || '新股无涨跌幅限制期间，四项预警暂不适用'
  }
  return { stockCode, detailWithMonitoring, monitoring, monitoringUnknown: monitoringContext.unknown, monitoringSummaries, marketDataAvailable, warnings, forecast }
}

function createStockPage({ nativeDetail = false } = {}) {
  const { searchStocks, getStockDetail, refreshStockDetail, refreshWatchlistDetails } = require('../../utils/api')
  return {
    data: {
      query: '', suggestions: [], suggestionHint: false, suggestionTotal: 0, selected: null, detail: null,
      watchlistItems: [], watchlistLimit: watchlist.LIMIT, watchlistRefreshing: false, selectedIsWatched: false, watchMenu: null,
      navigationStatusHeight: 0, navigationBarHeight: 44, navigationHeight: 44,
      nativeDetail, showBusinessEntries: !nativeDetail, showToolDisclaimer: true, toolDisclaimer: TOOL_DISCLAIMER, homeAdLoaded: false, showAdPlaceholders: uiConfig.showAdPlaceholders === true,
      detailLoading: false, detailError: '', searchError: '', searchFocused: false, dataUpdatedAt: '',
      futureTradeDates: [], nextDayForecastLine: '', nextDayForecastText: '正在核对下一交易日测算…', nextDayForecastNotice: '',
      dayOptions: ['10'], simulationExpanded: false, simulationReady: false, visibleDays: 2, simulationRewarded: false, simulationUnlocking: false,
      inputRows: createInputRows(2), matrixGroups: buildMatrixGroups(createInputRows(2)), sharingStock: false, shareAction: ''
    },
    onLoad(options = {}) {
      // Legacy native detail entry: establish Home before opening the inline
      // detail so cold shares also have an instantaneous return destination.
      if (nativeDetail && !this._inlineComponent && typeof getCurrentPages === 'function' && getCurrentPages().length === 1) {
        const shared = parseShareEntry(options)
        const stock = shared || watchlist.entry({ ts_code: options.ts_code })
        getApp().globalData.pendingStock = null
        this._stockDisposed = true
        return openMainPage(HOME_PAGE).then(ok => ok && stock ? openStockDetail(stock) : ok)
      }
      this._stockDisposed = false
      this._watchlist = watchlist.read()
      this.ensureStockCacheScope()
      this.syncWatchlist()
      this._simulationAccess = createRewardedAccess()
      adsConfig.policy('simulation_10d').then(policy => { if (!this._stockDisposed) this.setData({ simulationRewarded: policy.mode === 'rewarded' && policy.ready }) })
      if (typeof wx.showShareMenu === 'function') wx.showShareMenu({ menus: ['shareAppMessage', 'shareTimeline'], fail() {} })
      this.syncNavigationBar()
      const shared = parseShareEntry(options)
      if (shared) {
        const pending = getApp().globalData.pendingStock
        if (pending && pending.fromShare && pending.ts_code === shared.ts_code) {
          getApp().globalData.pendingStock = null
        }
        this._stockViews.delete(shared.ts_code)
        return this.data.nativeDetail ? this.chooseStock(shared) : openStockDetail(shared)
      }
      if (options.from === 'stock_share') return
      if (options.ts_code) return this.data.nativeDetail ? this.loadStockByCode(options.ts_code) : openStockDetail({ ts_code: options.ts_code })
    },
    onShow() {
      if (this._stockDisposed) return
      this.syncTabBar()
      this._watchlist = watchlist.read()
      this.ensureStockCacheScope()
      this.syncWatchlist()
      const state = getApp().globalData
      const pending = state.pendingStock
      if (pending) {
        state.pendingStock = null
        if (!this.data.nativeDetail) { openStockDetail(pending); return }
        if (pending.fromShare) {
          this._stockViews.delete(pending.ts_code)
          this.chooseStock(pending)
        } else if (this.data.selected && pending.ts_code === this.data.selected.ts_code && this.data.detail) {
          this.resetSimulationInputs()
        } else if (!this.data.selected || pending.ts_code !== this.data.selected.ts_code || !this.data.detailLoading) {
          this.chooseStock(pending)
        }
      }
      startBoundaryWatch(this, this.checkTimeBoundary)
    },
    syncNavigationBar() {
      this.setData({ pageLayoutStyle: contentStyle() })
      if (this.data.nativeDetail) { this.setData({ navigationHeight: 0 }); return }
      const window = typeof wx.getWindowInfo === 'function' ? wx.getWindowInfo() : {}
      const menu = typeof wx.getMenuButtonBoundingClientRect === 'function' ? wx.getMenuButtonBoundingClientRect() : null
      const statusHeight = Number(window.statusBarHeight) || 0
      const barHeight = menu && menu.height > 0 && menu.top >= statusHeight
        ? Math.max(44, (menu.top - statusHeight) * 2 + menu.height) : 44
      this.setData({ navigationStatusHeight: statusHeight, navigationBarHeight: barHeight, navigationHeight: statusHeight + barHeight })
    },
    onResize() {
      this.closeWatchActions()
      this.syncNavigationBar()
    },
    onHomeAdVisibility(event) {
      const loaded = Boolean(event.detail && event.detail.visible)
      if (loaded !== Boolean(this.data.homeAdLoaded)) this.setData({ homeAdLoaded: loaded })
    },
    checkTimeBoundary() {
      const date = stockBusinessDateKey()
      const boundary = businessBoundaryKey()
      const changed = (this._stockBusinessDate && date !== this._stockBusinessDate)
        || (this._stockBoundaryKey && boundary !== this._stockBoundaryKey)
      this._stockBusinessDate = date
      this._stockBoundaryKey = boundary
      this.ensureStockCacheScope()
      if (changed && this.data.selected) return this.reloadStockS1ForBoundary()
      if (!this.data.selected) return this.loadWatchlist({ realtime: !changed })
    },
    syncTabBar() {
      const menu = this.data.nativeDetail
        ? this.selectComponent && this.selectComponent('#main-navigation')
        : this.getTabBar && this.getTabBar()
      if (menu) menu.setData({ selected: this.data.nativeDetail ? -1 : 0, hide: Boolean(this.data.watchMenu) })
    },
    openDocument,
    openBusinessPage,
    onNavigationBack() { return backToStockSource(this) },
    openStockDetail(eventOrStock) {
      const stock = eventOrStock && eventOrStock.currentTarget
        ? this.data.suggestions[eventOrStock.currentTarget.dataset.index]
        : eventOrStock
      if (stock) this.dismissSearch({ clearQuery: true })
      return openStockDetail(stock)
    },
    onQueryInput(event) {
      // Native input may use a handler's return value as replacement text.
      // Never return a request Promise, or stringify an absent IME value.
      const query = event && event.detail && event.detail.value
      if (typeof query !== 'string') return
      this.invalidateSimulationAccess()
      this.detailRequestId = (this.detailRequestId || 0) + 1
      this.stockReadResult = null
      this.setData({ query, selected: null, detail: null, detailLoading: false, detailError: '', dataUpdatedAt: '' })
      this.searchSuggestions(query)
      if (!query.trim()) {
        this.loadWatchlist()
        // Explicitly restore the empty native value after deletion. Keep
        // nonempty edits void so the keyboard owns composition and cursor.
        return query
      }
    },
    searchSuggestions(query) {
      this._searchActive = true
      if (this.searchTimer) clearTimeout(this.searchTimer)
      this.searchTimer = null
      this.searchRequestId = (this.searchRequestId || 0) + 1
      const requestId = this.searchRequestId
      this.setData({ suggestions: [], suggestionHint: false, suggestionTotal: 0, searchError: '' })
      if (typeof query !== 'string' || !query.trim()) return
      this.searchTimer = setTimeout(() => {
        this.searchTimer = null
        searchStocks(query).then((result) => {
          if (requestId !== this.searchRequestId) return
          this.setData({ suggestions: result.items || [], suggestionHint: Boolean(result.hasMore), suggestionTotal: Number(result.total || 0), searchError: '' })
        }).catch(() => {
          if (requestId !== this.searchRequestId) return
          this.setData({ suggestions: [], suggestionHint: false, suggestionTotal: 0, searchError: '搜索失败，请稍后重试' })
        })
      }, 250)
    },
    onSearchFocus() {
      this._launchAdNavigationVersion = (this._launchAdNavigationVersion || 0) + 1
      this._searchActive = true
      this.setData({ searchFocused: true })
      const query = typeof this.data.query === 'string' ? this.data.query : ''
      if (query.trim() && !this.data.selected && !this.data.suggestions.length) this.searchSuggestions(query)
    },
    onSearchBlur() { this.setData({ searchFocused: false }) },
    keepSearchOpen() {},
    dismissSearch(options = {}) {
      if (!options.clearQuery && !this._searchActive && !this.data.suggestions.length && !this.data.suggestionHint && !this.data.searchError && !this.searchTimer) return
      this._searchActive = false
      if (this.searchTimer) clearTimeout(this.searchTimer)
      this.searchTimer = null
      this.searchRequestId = (this.searchRequestId || 0) + 1
      this.setData({ ...(options.clearQuery ? { query: '' } : {}), searchFocused: false, suggestions: [], suggestionHint: false, suggestionTotal: 0, searchError: '' })
      if (options.hideKeyboard !== false && typeof wx.hideKeyboard === 'function') wx.hideKeyboard({ fail() {} })
    },
    clearQuery(options = {}) {
      this.invalidateSimulationAccess()
      if (this.searchTimer) clearTimeout(this.searchTimer)
      this.searchRequestId = (this.searchRequestId || 0) + 1
      this.detailRequestId = (this.detailRequestId || 0) + 1
      this.stockReadResult = null
      this.setData({ query: '', suggestions: [], suggestionHint: false, suggestionTotal: 0, searchError: '', selected: null, detail: null, detailLoading: false, detailError: '', dataUpdatedAt: '' })
      if (options.reloadWatchlist !== false) return this.loadWatchlist()
    },
    loadStockByCode(tsCode) {
      if (!tsCode) return
      this.chooseStock({ ts_code: tsCode, symbol: tsCode.split('.')[0], name: '正在加载' })
    },
    ensureStockCacheScope() {
      const boundary = businessBoundaryKey()
      if (stockMemory.boundary !== boundary) {
        stockMemory.boundary = boundary
        stockMemory.views = new Map()
        stockMemory.summaries = new Map()
      }
      this._stockViews = stockMemory.views
      this._stockCacheBoundary = boundary
      if (this._watchlistBoundary !== boundary) {
        this._watchlistBoundary = boundary
        this._watchlistSummaries = stockMemory.summaries
        this._watchlistLoad = null
        if ((this._watchlist || []).length) this.syncWatchlist({ watchlistRefreshing: false })
      }
    },
    syncWatchlist(extra = {}, selectedCode = (this.data.selected || {}).ts_code) {
      const stocks = this._watchlist || []
      this.setData({
        watchlistItems: stocks.map(stock => watchlist.card(stock, this._watchlistSummaries?.get(stock.ts_code))),
        selectedIsWatched: stocks.some(stock => stock.ts_code === selectedCode),
        ...extra
      })
    },
    toggleWatchlist() {
      const detail = this.data.detail
      if (!detail) return
      const stock = watchlist.entry({
        ts_code: detail.ts_code || (this.data.selected || {}).ts_code,
        name: detail.name
      })
      if (!stock) return
      const stocks = this._watchlist || []
      const exists = stocks.some(item => item.ts_code === stock.ts_code)
      if (!exists && stocks.length >= watchlist.LIMIT) {
        wx.showToast({ title: `最多添加 ${watchlist.LIMIT} 只自选股，请先移除一只`, icon: 'none' })
        return
      }
      const next = exists ? stocks.filter(item => item.ts_code !== stock.ts_code) : [...stocks, stock]
      try {
        watchlist.save(next)
      } catch (_) {
        wx.showToast({ title: '本机保存失败，请重试', icon: 'none' })
        return
      }
      this._watchlist = next
      if (exists) this._watchlistSummaries?.delete(stock.ts_code)
      else {
        const raw = this.stockReadResult?.ts_code === stock.ts_code ? this.stockReadResult : detail
        this.saveWatchlistSummary(stock.ts_code, raw, presentStockSignals(raw, stock))
      }
      if (exists) this.syncWatchlist()
      wx.showToast({ title: exists ? '已移出自选' : '已加入自选', icon: 'none' })
    },
    openWatchlistStock(event) {
      if (Date.now() < (this._watchTapAfter || 0)) return
      if (this.data.watchMenu) return this.closeWatchActions()
      const code = event.currentTarget.dataset.code
      const stock = (this._watchlist || []).find(item => item.ts_code === code)
      if (stock) return this.openStockDetail(stock)
    },
    openWatchActions(event) {
      const code = event.currentTarget.dataset.code
      const stocks = this._watchlist || []
      const index = stocks.findIndex(stock => stock.ts_code === code)
      if (index < 0) return
      this._launchAdNavigationVersion = (this._launchAdNavigationVersion || 0) + 1
      const stock = stocks[index]
      this._watchMenuIntent = (this._watchMenuIntent || 0) + 1
      this._watchTapAfter = Date.now() + 350
      if (typeof wx.hideKeyboard === 'function') wx.hideKeyboard({ fail() {} })
      this.setData({ watchMenu: { code, name: stock.name, symbol: stock.symbol, first: index === 0, last: index === stocks.length - 1 } })
      this.syncTabBar()
      if (typeof wx.vibrateShort === 'function') wx.vibrateShort({ type: 'light', fail() {} })
    },
    closeWatchActions() {
      this._watchMenuIntent = (this._watchMenuIntent || 0) + 1
      if (!this.data.watchMenu) return
      this._watchTapAfter = Date.now() + 350
      if (typeof wx.hideKeyboard === 'function') wx.hideKeyboard({ fail() {} })
      this.setData({ watchMenu: null })
      this.syncTabBar()
    },
    preventWatchMenuScroll() {},
    applyWatchAction(event) {
      const menu = this.data.watchMenu
      if (!menu) return
      const action = event.currentTarget.dataset.action
      const stocks = this._watchlist || []
      const index = stocks.findIndex(stock => stock.ts_code === menu.code)
      if (index < 0) return this.closeWatchActions()
      const next = [...stocks]
      if (action === 'delete') next.splice(index, 1)
      else if (action === 'up' && index > 0) next.splice(index - 1, 0, next.splice(index, 1)[0])
      else if (action === 'down' && index < stocks.length - 1) next.splice(index + 1, 0, next.splice(index, 1)[0])
      else return
      try {
        watchlist.save(next)
      } catch (_) {
        wx.showToast({ title: '本机保存失败，请重试', icon: 'none' })
        return
      }
      this._watchlist = next
      if (action === 'delete') this._watchlistSummaries?.delete(menu.code)
      this.closeWatchActions()
      this.syncWatchlist()
      if (action === 'delete') wx.showToast({ title: '已移出自选', icon: 'none' })
    },
    saveWatchlistSummary(code, detail, signals) {
      if (!(this._watchlist || []).some(stock => stock.ts_code === code)) return
      this.ensureStockCacheScope()
      const stale = detail.result_state === 'stale' || detail.refresh_state === 'failed'
      const summary = watchlist.summarize(detail, signals, { stale })
      this._watchlistSummaries.set(code, summary)
      this.syncWatchlist()
      // Inline details and the Home controller can hold different module/cache
      // instances after compilation. Publish the confirmed view explicitly;
      // returning Home must not resurrect an older badge group or metric set.
      const root = this._secondaryRoot
      if (root && root !== this && typeof root.ensureStockCacheScope === 'function') {
        root.ensureStockCacheScope()
        root._watchlistSummaries.set(code, summary)
        root.syncWatchlist()
      }
    },
    loadWatchlist({ manual = false, realtime = true } = {}) {
      if (!(this._watchlist || []).length) return Promise.resolve()
      this.ensureStockCacheScope()
      if (this._watchlistLoad) return this._watchlistLoad
      const summaries = this._watchlistSummaries
      const stocks = this._watchlist.filter(stock => manual || !summaries.has(stock.ts_code))
      if (!stocks.length) return Promise.resolve()
      const boundary = this._watchlistBoundary
      let next = 0
      let failed = false
      const isCurrent = () => !this._stockDisposed && this._watchlistLoad === run && businessBoundaryKey() === boundary
      const worker = async () => {
        while (isCurrent() && next < stocks.length) {
          const stock = stocks[next++]
          const code = stock.ts_code
          let previous = summaries.get(code)
          const publish = (detail, intermediate = false) => {
            if (!detail || !isCurrent() || summaries.get(code) !== previous || !this._watchlist.some(item => item.ts_code === code)) return
            // Latest S1 still authorizes S2. Do not repaint an existing live
            // card with a close-price intermediate before that S2 completes.
            if (intermediate && previous && realtime && detail.realtimeRefreshAllowed !== false) return
            this.saveWatchlistSummary(code, detail, presentStockSignals(detail, stock))
            this.saveStockView(detail, '')
            previous = summaries.get(code)
          }
          try {
            // Match prediction refresh: manual reads a new S1 through the
            // shared API helper; first-open S2 reuses the S1 just displayed.
            let detail
            if (manual) {
              detail = await refreshStockDetail(code, this._stockViews.get(code)?.detail, { onS1: value => publish(value, true) })
            } else {
              detail = await getStockDetail(code)
              if (!detail) throw new Error('行情暂不可用')
              publish(detail, true)
              if (isCurrent() && realtime && detail.realtimeRefreshAllowed && summaries.get(code) === previous && this._watchlist.some(item => item.ts_code === code)) {
                detail = await refreshStockDetail(code, detail, { reuseContext: true })
              }
            }
            if (!detail) throw new Error('行情暂不可用')
            if (detail.refresh_state === 'failed' || detail.result_state === 'stale') failed = true
            publish(detail)
          } catch (_) {
            if (!isCurrent()) return
            failed = true
            if (summaries.get(code) !== previous || !this._watchlist.some(item => item.ts_code === code)) continue
            // No new S1 was acquired. Keep the entire last confirmed card;
            // mutating only state/triggered leaves its old badges inconsistent.
            // S2 failures after a successful S1 are published above as stale.
            this.syncWatchlist()
          }
        }
      }
      this.syncWatchlist({ watchlistRefreshing: true })
      const run = Promise.resolve().then(async () => {
        if (stocks.length > 1 && typeof refreshWatchlistDetails === 'function') {
          const previous = new Map(stocks.map(stock => [stock.ts_code, summaries.get(stock.ts_code)]))
          const publish = (batch, intermediate = false) => {
            let changed = false
            for (const detail of batch.items || []) {
              const code = detail.ts_code
              if (!isCurrent() || !previous.has(code) || summaries.get(code) !== previous.get(code)
                || !this._watchlist.some(item => item.ts_code === code)) continue
              if (detail.readError) { failed = true; continue }
              if (intermediate && previous.get(code) && realtime
                && batch.realtimeRefreshAllowed !== false && detail.realtimeRefreshAllowed !== false) continue
              // A batch token is never put in a single-stock cached view.
              // Opening detail still obtains its own authorized stock context.
              if (detail.refresh_state === 'failed' || detail.result_state === 'stale' || batch.refresh_state === 'failed') failed = true
              const result = batch.refresh_state === 'failed'
                ? { ...detail, refresh_state: 'failed', result_state: 'stale' } : detail
              summaries.set(code, watchlist.summarize(result, presentStockSignals(result, detail), {
                stale: result.result_state === 'stale' || result.refresh_state === 'failed'
              }))
              previous.set(code, summaries.get(code))
              changed = true
            }
            if (changed && isCurrent()) this.syncWatchlist()
          }
          try {
            const result = await refreshWatchlistDetails(stocks.map(stock => stock.ts_code), { realtime, onS1: value => publish(value, true) })
            publish(result)
            return
          } catch (error) {
            if (!error.batchUnsupported) { failed = true; return }
          }
        }
        // Compatibility with347 uses the original two workers; simply
        //increasing concurrency regresses on the0.25-core instance.
        await Promise.all([worker(), worker()])
      }).finally(() => {
        if (this._watchlistLoad !== run) return
        this._watchlistLoad = null
        if (this._stockDisposed) return
        this.syncWatchlist({ watchlistRefreshing: false })
        if (manual && failed) wx.showToast({ title: '部分自选股刷新失败，请重试', icon: 'none' })
      })
      this._watchlistLoad = run
      return run
    },
    refreshWatchlist() {
      return this.loadWatchlist({ manual: true })
    },
    saveStockView(detail, error = this.data.detailError) {
      this.ensureStockCacheScope()
      const code = detail && (detail.ts_code || (this.data.selected || {}).ts_code)
      if (!code) return
      if ((detail.stockState || {}).marketDataState === 'unavailable' || (detail.dataQuality || {}).isComplete === false) {
        this._stockViews.delete(code)
        return
      }
      this._stockViews.delete(code)
      this._stockViews.set(code, { detail, error })
      // Bound memory on the client; raw market inputs only, never simulation input or grants.
      if (this._stockViews.size > watchlist.LIMIT) this._stockViews.delete(this._stockViews.keys().next().value)
    },
    chooseStock(eventOrStock) {
      const stock = eventOrStock && eventOrStock.currentTarget
        ? this.data.suggestions[eventOrStock.currentTarget.dataset.index]
        : eventOrStock
      if (!stock || !stock.ts_code) return
      this.dismissSearch({ clearQuery: true })
      this.closeWatchActions()
      this.invalidateSimulationAccess()
      this._stockBusinessDate = stockBusinessDateKey()
      this._stockBoundaryKey = businessBoundaryKey()
      this.ensureStockCacheScope()
      const initialBoundary = this._stockBoundaryKey
      getApp().globalData.lastStock = stock
      const inputRows = createInputRows(2, this.data.futureTradeDates)
      this.detailRequestId = (this.detailRequestId || 0) + 1
      const requestId = this.detailRequestId
      this.setData({ selected: stock, detail: null, detailLoading: true, detailError: '', dataUpdatedAt: '', nextDayForecastLine: '', nextDayForecastText: '正在核对下一交易日测算…', nextDayForecastNotice: '', query: '', suggestions: [], suggestionHint: false, inputRows, matrixGroups: buildMatrixGroups(inputRows), simulationExpanded: false, simulationReady: false, visibleDays: 2 })
      this.syncWatchlist()
      const render = detail => {
        if (requestId !== this.detailRequestId || initialBoundary !== businessBoundaryKey()) return detail
        if (requestId === this.detailRequestId) this.stockReadResult = detail
        this.renderStockDetail(detail, { items: detail.monitoringFacts || [] }, stock, requestId)
        this.showQuoteRefreshState(detail, requestId)
        this.saveStockView(detail)
        return detail
      }
      const cached = this._stockViews.get(stock.ts_code)
      if (cached) {
        render(cached.detail)
        this.setData({ detailError: cached.error || this.data.detailError })
        this.saveStockView(cached.detail)
        return Promise.resolve(cached.detail)
      }
      return getStockDetail(stock.ts_code).then(render).then(detail => {
        if (requestId !== this.detailRequestId || initialBoundary !== businessBoundaryKey() || !detail.realtimeRefreshAllowed) return
        return refreshStockDetail(stock.ts_code, detail, { reuseContext: true }).then(render)
          .catch(() => {
            if (requestId === this.detailRequestId) {
              this.setData({ detailError: '实时行情刷新失败，当前保留上次数据（可能已过期），请下拉刷新重试' })
              if (this.stockReadResult) this.saveStockView(this.stockReadResult)
            }
          })
      }).catch((error) => {
        if (requestId !== this.detailRequestId) return
        const message = error && error.message ? String(error.message) : ''
        const isDataError = /数据库|收益向量|基线|交易区间|共同交易/.test(message)
        this.setData({ detailLoading: false, detailError: isDataError ? message : '行情暂时不可用，请稍后重试' })
      })
    },
    onPullDownRefresh() {
      if (this._stockBoundaryKey && this._stockBoundaryKey !== businessBoundaryKey()) {
        return Promise.resolve(this.checkTimeBoundary()).then(() => this.onPullDownRefresh())
      }
      const stock = this.data.selected
      if (!stock) return this.refreshWatchlist().finally(() => wx.stopPullDownRefresh())
      if (!stock || this.data.detailLoading || this.detailRefreshPromise) {
        wx.stopPullDownRefresh()
        return this.detailRefreshPromise || Promise.resolve()
      }
      const requestId = this.detailRequestId
      const boundary = businessBoundaryKey()
      const render = detail => {
        if (requestId !== this.detailRequestId || boundary !== businessBoundaryKey()) return
        this.stockReadResult = detail
        this.renderStockDetail(detail, { items: detail.monitoringFacts || [] }, stock, requestId)
        this.showQuoteRefreshState(detail, requestId)
        this.saveStockView(detail)
      }
      const request = refreshStockDetail(stock.ts_code, this.stockReadResult, { onS1: render }).then(render).catch(() => {
        if (requestId === this.detailRequestId) wx.showToast({ title: '刷新失败，请稍后重试', icon: 'none' })
      })
      this.detailRefreshPromise = request.finally(() => {
        this.detailRefreshPromise = null
        wx.stopPullDownRefresh()
      })
      return this.detailRefreshPromise
    },
    showQuoteRefreshState(detail, requestId) {
      if (requestId !== this.detailRequestId) return
      const reasons = detail.reasons || []
      if (reasons.includes('INDEX_QUOTE_UNAVAILABLE')) {
        this.setData({ detailError: '价格已更新，指数行情未匹配，规则计算保留已确认基线' })
      } else if (detail.refresh_state === 'failed' || detail.result_state === 'stale') {
        this.setData({ detailError: '最新行情刷新失败，当前保留上次数据，请下拉刷新重试' })
      }
    },
    reloadStockS1ForBoundary() {
      this.ensureStockCacheScope()
      const stock = this.data.selected
      if (!stock) return Promise.resolve()
      const requestId = this.detailRequestId = (this.detailRequestId || 0) + 1
      const boundary = businessBoundaryKey()
      this.stockReadResult = null
      this.setData({ detail: null, detailLoading: true, detailError: '', dataUpdatedAt: '', futureTradeDates: [], simulationReady: false, nextDayForecastLine: '', nextDayForecastText: '正在核对下一交易日测算…', nextDayForecastNotice: '' })
      return getStockDetail(stock.ts_code).then(detail => {
        if (requestId !== this.detailRequestId || boundary !== businessBoundaryKey()) return
        this.stockReadResult = detail
        this.renderStockDetail(detail, { items: detail.monitoringFacts || [] }, stock, requestId)
        this.saveStockView(detail)
        // Boundary changes replace S1 only; S2 remains first-open/manual only.
      }).catch(() => {
        if (requestId === this.detailRequestId) this.setData({ detailLoading: false, detailError: '行情暂时不可用，请手动刷新重试' })
      })
    },
    renderStockDetail(detail, monitorSnapshot, stock, requestId) {
        if (requestId !== this.detailRequestId) return
        const signals = presentStockSignals(detail, stock, monitorSnapshot.items)
        const { stockCode, detailWithMonitoring, monitoring, monitoringSummaries, marketDataAvailable, warnings, forecast } = signals
        const futureTradeDates = detailWithMonitoring.futureTradeDates || []
        const baseKey = simulationBaselineKey(stockCode, detailWithMonitoring, futureTradeDates)
        const sameBaseline = this._simulationBaseline === baseKey
        if (!sameBaseline) this.invalidateSimulationAccess()
        this._simulationBaseline = baseKey
        const visibleDays = sameBaseline ? this.data.visibleDays : 2
        const inputs = createInputRows(visibleDays, futureTradeDates).map((row, index) => sameBaseline && this.data.inputRows[index]
          ? { ...row, stock: this.data.inputRows[index].stock, index: this.data.inputRows[index].index } : row)
        const rows = calculateSimulationRows(inputs, detailWithMonitoring)
        const displayDetail = {
          ...detailWithMonitoring,
          statusDisplay: statusLabel(detailWithMonitoring.statusDisplay || (detailWithMonitoring.status === '正常' ? SAFE_LABEL : '状态异常')),
          marketStatusDisplay: detailWithMonitoring.marketStatusDisplay || (detailWithMonitoring.statusReason ? `已触发 · ${detailWithMonitoring.statusReason}` : '当前行情规则未触发'),
          change: detailWithMonitoring.change == null || detailWithMonitoring.change === '' ? '--' : String(detailWithMonitoring.change),
          changeClass: changeClass(detailWithMonitoring.change),
          dataQuality: detailWithMonitoring.dataQuality || {},
          warnings,
          alerts: presentAlerts(detailWithMonitoring.alerts),
          monitoringSummaries,
          monitoringSummary: monitoringSummaries.find(item => !item.pendingStart) || null,
          tradingBanner: tradingBanner(detailWithMonitoring.stockState)
        }
        displayDetail.currentTriggered = forecast.currentTriggered
        displayDetail.futureForecastLine = forecast.futureLine || ''
        displayDetail.futureForecastText = forecast.futureText || ''
        const displayStatus = stockStatus(detailWithMonitoring, signals, {
          stale: detail.result_state === 'stale' || detail.refresh_state === 'failed'
        })
        Object.assign(displayDetail, { displayState: displayStatus.state, displayBadges: displayStatus.badges,
          explanation: stockExplanation(detailWithMonitoring, signals, displayStatus), summaryStatus: displayStatus.label,
          summaryTone: displayStatus.tone, statusClass: displayStatus.statusClass })
        const paused = ['suspended', 'terminated'].includes(displayStatus.state)
        if (paused) { displayDetail.currentPrice = '—'; displayDetail.change = '—'; displayDetail.changeClass = 'neutral'; displayDetail.currentTriggered = false; displayDetail.tradingBanner = null }
        const dataUpdatedAt = formatUpdatedAt((detailWithMonitoring.dataQuality || {}).quoteUpdatedAt || detailWithMonitoring.tradeDate)
        this.setData({ selected: { ...stock, ...detailWithMonitoring }, detail: displayDetail, detailLoading: false, detailError: '', dataUpdatedAt, futureTradeDates, visibleDays, simulationExpanded: visibleDays === 10, inputRows: rows, matrixGroups: buildMatrixGroups(rows), simulationReady: marketDataAvailable, query: '', nextDayForecastLine: paused ? '' : forecast.line, nextDayForecastText: paused ? tradingDescription(detailWithMonitoring.stockState) : forecast.text, nextDayForecastNotice: paused ? '' : forecast.notice || '' })
        this.saveWatchlistSummary(stockCode, detail, signals)
        this.prepareStockShareCover()
    },
    invalidateSimulationAccess() {
      this._simulationEpoch = (this._simulationEpoch || 0) + 1
      if (this._simulationAccess) this._simulationAccess.reset()
      this._simulationBaseline = null
    },
    resetSimulationInputs() {
      this.invalidateSimulationAccess()
      if (this.data.detail) this._simulationBaseline = simulationBaselineKey(
        (this.data.selected || {}).ts_code || this.data.detail.ts_code,
        this.data.detail, this.data.futureTradeDates
      )
      const inputRows = calculateSimulationRows(createInputRows(2, this.data.futureTradeDates), this.data.detail)
      this.setData({ simulationExpanded: false, visibleDays: 2, inputRows, matrixGroups: buildMatrixGroups(inputRows), simulationReady: Boolean(this.data.detail) })
    },
    async expandSimulation() {
      if (this.data.sharingStock) return
      if (this.data.simulationExpanded) return
      const detail = this.data.detail
      if (!detail || !this.data.simulationReady || (detail.simulationApplicability && detail.simulationApplicability.applicable !== true) ||
          (detail.stockState || {}).marketDataState === 'unavailable' || (detail.dataQuality || {}).isComplete === false) {
        wx.showToast({ title: (detail && (detail.simulationApplicability || {}).message) || '模拟数据暂不可用', icon: 'none' }); return
      }
      if (this.data.simulationUnlocking) return
      if (!this._simulationAccess) this._simulationAccess = createRewardedAccess()
      const epoch = this._simulationEpoch || 0
      const activityVersion = this._inlineActivityVersion
      const current = () => !this._stockDisposed && epoch === (this._simulationEpoch || 0)
        && (!this._inlineComponent || this.properties.active && activityVersion === this._inlineActivityVersion)
      const key = JSON.stringify([epoch, (this.data.selected || {}).ts_code, detail.tradeDate || ''])
      this.setData({ simulationUnlocking: true })
      const allowed = await this._simulationAccess.request('simulation_10d', key, current)
      if (this._stockDisposed) return
      this.setData({ simulationUnlocking: false })
      if (!allowed || !current()) return
      const nextRows = createInputRows(10, this.data.futureTradeDates)
      const inputRows = calculateSimulationRows(nextRows.map((item, index) => ({ ...item, stock: this.data.inputRows[index] ? this.data.inputRows[index].stock : item.stock, index: this.data.inputRows[index] ? this.data.inputRows[index].index : item.index })), this.data.detail)
      this.setData({ simulationExpanded: true, visibleDays: 10, inputRows, matrixGroups: buildMatrixGroups(inputRows) })
    },
    editRow(event) {
      if (this.data.sharingStock) return
      const { row, field } = event.currentTarget.dataset
      const value = event.detail.value
      const rows = this.data.inputRows.map((item, index) => index === Number(row)
        ? { ...item, [field]: value, stockSelectAll: false, indexSelectAll: false }
        : item)
      const calculatedRows = calculateSimulationRows(rows, this.data.detail)
      this.setData({ inputRows: calculatedRows, matrixGroups: buildMatrixGroups(calculatedRows) })
    },
    selectInput(event) {
      const { row, field } = event.currentTarget.dataset
      const rows = this.data.inputRows.map((item, index) => index === Number(row)
        ? { ...item, stockSelectAll: field === 'stock', indexSelectAll: field === 'index' }
        : item)
      this.setData({ inputRows: rows, matrixGroups: buildMatrixGroups(rows) })
    },
    blurInput(event) {
      const { row } = event.currentTarget.dataset
      const rows = this.data.inputRows.map((item, index) => index === Number(row)
        ? { ...item, stockSelectAll: false, indexSelectAll: false }
        : item)
      this.setData({ inputRows: rows, matrixGroups: buildMatrixGroups(rows) })
    },
    clearInputs() {
      if (this.data.sharingStock) return
      const inputRows = calculateSimulationRows(createInputRows(this.data.visibleDays, this.data.futureTradeDates), this.data.detail)
      this.setData({ inputRows, matrixGroups: buildMatrixGroups(inputRows) })
    },
    stockShareSnapshot() {
      // Share the normal two-day baseline, never the sender's custom input.
      const rows = calculateSimulationRows(createInputRows(2, this.data.futureTradeDates), this.data.detail)
      return captureStockShare(this.data, rows)
    },
    prepareStockShareCover() {
      this._stockShareCover = null
      this._stockShareCoverVersion = (this._stockShareCoverVersion || 0) + 1
      if (this._stockDisposed || !this.data.detail || typeof wx.createSelectorQuery !== 'function') return
      if (this._stockShareCoverTask) return this._stockShareCoverTask
      const work = async () => {
        let version
        do {
          version = this._stockShareCoverVersion
          const snapshot = captureStockShare(this.data)
          const boundary = businessBoundaryKey()
          try {
            const image = await renderStockShare(this, snapshot, wx, true)
            if (!this._stockDisposed && version === this._stockShareCoverVersion &&
                boundary === businessBoundaryKey() && snapshot.code === (this.data.detail || {}).ts_code) {
              this._stockShareCover = { path: image.path, code: snapshot.code, boundary }
            }
          } catch (_) { /* Keep the safe static cover when canvas is unavailable. */ }
        } while (!this._stockDisposed && version !== this._stockShareCoverVersion && this.data.detail)
      }
      this._stockShareCoverTask = Promise.resolve().then(work).catch(() => {}).finally(() => { this._stockShareCoverTask = null })
      return this._stockShareCoverTask
    },
    stockShareMetadata() {
      const metadata = shareMetadata(this.data)
      const cover = this._stockShareCover
      if (cover && cover.code === (this.data.detail || {}).ts_code && cover.boundary === businessBoundaryKey()) metadata.imageUrl = cover.path
      return metadata
    },
    async saveStockPage() {
      if (this.data.sharingStock) return
      let signature
      try { signature = stockSaveSignature(this.data) } catch (error) {
        wx.showToast({ title: error.message, icon: 'none' }); return
      }
      const boundary = businessBoundaryKey()
      const epoch = this._simulationEpoch
      const isCurrent = () => {
        if (this._stockDisposed || epoch !== this._simulationEpoch || boundary !== businessBoundaryKey()) return false
        try { return stockSaveSignature(this.data) === signature } catch (_) { return false }
      }
      try {
        await new Promise(resolve => this.setData({ sharingStock: true, shareAction: 'save' }, resolve))
        if (!isCurrent()) return
        const image = await renderCurrentStockSave(this, isCurrent)
        if (!isCurrent()) return
        await saveStockShareImage(image.path)
        if (isCurrent()) wx.showToast({ title: '已保存到相册', icon: 'success' })
      } catch (error) {
        if (isCurrent()) wx.showToast({ title: error.message || '图片生成失败，请重试', icon: 'none' })
      } finally {
        if (!this._stockDisposed) this.setData({ sharingStock: false, shareAction: '' })
      }
    },
    onShareAppMessage() {
      const { path, imageUrl } = this.stockShareMetadata()
      return { path, imageUrl }
    },
    onShareTimeline() {
      const { query, imageUrl } = this.stockShareMetadata()
      return { query, imageUrl }
    },
    onHide() {
      this.dismissSearch({ hideKeyboard: false, clearQuery: true })
      this.closeWatchActions()
      stopBoundaryWatch(this)
    },
    onUnload() {
      this.closeWatchActions()
      this._stockDisposed = true
      this._stockViews = new Map()
      if (this._simulationAccess) this._simulationAccess.dispose()
      stopBoundaryWatch(this)
      this.detailRequestId = (this.detailRequestId || 0) + 1
      this.searchRequestId = (this.searchRequestId || 0) + 1
      if (this.searchTimer) clearTimeout(this.searchTimer)
    },
  }
}

// 纯计算函数导出给前端回归测试；小程序运行时不影响 Page 注册。
if (typeof module !== 'undefined') module.exports = { presentStockSignals, createStockPage, additionalRiseToThreshold, bestDeviation, buildMatrixGroups, buildNextDayForecast, calculateSimulationRows, createInputRows, nearestUpwardThreshold, presentWarnings, summaryStatus, formatMonthDay, monitoringRuleLabel, formatMonitoringSummary, remainingMonitoringDays, findStockMonitoring, selectStockMonitoring, currentSevereRuleTexts, tradingBanner }
