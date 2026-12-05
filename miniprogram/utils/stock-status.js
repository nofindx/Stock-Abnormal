// One display policy for watchlist, detail and shared/saved results.
// This does not alter warning values, announcement facts or reset decisions.
const { businessDateKey } = require('./business-boundary')
const { SAFE_LABEL, measurementText } = require('./tool-copy')
const MONITOR_TONES = new Set(['ordinary', 'severe-10d', 'severe-30d', 'delisting-warning'])
function monitoringRecordsContext(detail = {}, signals = {}, includePending = false) {
  // An explicit empty current-record list is authoritative. A legacy scalar
  // regulatoryState can include count/reset facts and cannot grant monitoring.
  const candidates = Array.isArray(detail.monitoringRecords) ? detail.monitoringRecords
    : [signals.monitoring, detail.monitoring, ...((detail.stockState || {}).facts || [])]
  const today = businessDateKey().replace(/-/g, '')
  const code = String(detail.ts_code || detail.symbol || '').split('.')[0]
  const day = value => {
    const text = String(value || '').replace(/-/g, '')
    if (!/^\d{8}$/.test(text)) return ''
    const year = Number(text.slice(0, 4)), month = Number(text.slice(4, 6)), date = Number(text.slice(6, 8))
    const parsed = new Date(Date.UTC(year, month - 1, date))
    return parsed.getUTCFullYear() === year && parsed.getUTCMonth() === month - 1 && parsed.getUTCDate() === date ? text : ''
  }
  let unknown = false
  const records = candidates.filter(item => {
    if (!item || !MONITOR_TONES.has(item.riskTone)) return false
    const member = String(item.ts_code || item.symbol || '').split('.')[0]
    if (code && member && code !== member) return false
    if (item.active === false && !item.confirmedPendingStart) return false
    const dates = (item.monitorDates || []).map(day).filter(Boolean).sort()
    const start = day(item.monitorStartDate) || dates[0]
    const end = day(item.monitorEndDate) || dates[dates.length - 1]
    if (!start || !end || end < start) { unknown = true; return false }
    if (end < today) return false
    if (start > today || item.confirmedPendingStart) return includePending && item.confirmedPendingStart === true
      && ['severe-10d', 'severe-30d'].includes(item.riskTone)
    return item.active !== false
  })
  return { records, unknown }
}
function currentMonitoringRecords(detail, signals, includePending) { return monitoringRecordsContext(detail, signals, includePending).records }
function isDelistingPeriod(item) {
  return item.delistingActive === true || ['退市倒计时', '退市整理期'].includes(item.monitorType)
}
const RULES = [
  { key: 'ordinary_3d', title: '3 日偏离' },
  { key: 'same_direction_10d', title: '10 日同向' },
  { key: 'severe_10d', title: '10 日偏离' },
  { key: 'severe_30d', title: '30 日偏离' }
]
const BADGES = {
  safe: [SAFE_LABEL, 'safe'], risk: ['风险', 'warning'], triggered: ['触发', 'severe'],
  regulated: ['监管中', 'severe'], suspended: ['停牌', 'severe'], terminated: ['退市', 'severe'],
  delisting: ['退市整理', 'severe'], 'not-applicable': ['新股', 'unknown'], unknown: ['未知', 'unknown']
}
function badge(state, historical = false) {
  const [label, tone] = BADGES[state]
  return { key: state, state, label: label + (historical ? '·停牌前' : ''), tone }
}
function displayDate(value) {
  const digits = String(value || '').replace(/-/g, '')
  return /^\d{8}$/.test(digits) ? `${digits.slice(0, 4)}-${digits.slice(4, 6)}-${digits.slice(6, 8)}` : ''
}
function stockStatus(detail = {}, signals = {}, { stale = false, ignoreOrdinary = false } = {}) {
  const axis = detail.stockState || {}, forecast = signals.forecast || {}
  const warnings = signals.warnings || detail.warnings || []
  const context = monitoringRecordsContext(detail, signals), records = context.records
  const suspended = axis.tradingState === 'suspended', terminated = axis.tradingState === 'terminated'
  const ipo = detail.ruleApplicability?.applicable === false
  const delisting = records.some(isDelistingPeriod)
  // A delisting warning alone is regulation, not proof that the period has begun.
  const regulated = records.some(item => !delisting || item.riskTone !== 'delisting-warning')
  const triggeredItems = [], riskItems = []
  const eligibleOrdinary = regulated || delisting
  const ruleFor = (item, index) => RULES.find(rule => rule.title.replace(/ /g, '') === String(item.title || '').replace(/ /g, '')) || RULES[index]
  const known = item => item && !['unavailable', 'not_applicable'].includes(item.availability)
    && item.exact_count !== null && !(item.pendingEvents || []).length
  if (!stale && !ipo) warnings.forEach((item, index) => {
    const rule = ruleFor(item, index)
    if (!rule || (rule.key === 'ordinary_3d' && (ignoreOrdinary || !eligibleOrdinary))) return
    const raw = (detail.warnings || []).find(w => w.title === item.title) || item
    if (!known(raw)) return
    const limit = Number(item.countLimit) || Number(String(raw.target || '').match(/(\d+)\s*次/)?.[1])
    // Summary capsules concern upward conditions only. Downward evidence is
    // retained unchanged in the four metrics, including during regulation.
    const upTriggered = raw.upTriggered === true || item.upTriggered === true
      || (rule.key === 'same_direction_10d' && limit > 0 && Number(raw.up) >= limit)
    const directions = upTriggered ? ['up'] : []
    for (const direction of directions) {
      const value = rule.key === 'same_direction_10d'
        ? `${raw[direction] == null ? item.count || '' : raw[direction]}次${direction === 'down' ? '下跌' : direction === 'up' ? '上涨' : ''}`
        : String((direction === 'down' ? raw.downValue : raw.upValue || raw.value) || item.currentText || '')
      triggeredItems.push({ ...rule, direction, text: `${rule.title} ${value}`.trim() })
    }
    // Near-count/price progress is not a new severe-risk prediction. Only
    // regulated ordinary3d has a current warning; other pending risks need
    // an actual valid upward forecast below. Keep the four metrics intact.
    const upValue = Number.parseFloat(String(raw.upValue ?? raw.value ?? item.currentText ?? ''))
    const upwardWarning = rule.key === 'ordinary_3d' && item.tone === 'warning'
      && upValue > 0 && !String(item.currentText || '').startsWith('-')
    if (!directions.length && upwardWarning && (rule.key !== 'ordinary_3d' || eligibleOrdinary)) {
      riskItems.push({ ...rule, direction: 'up', source: 'current', text: rule.title })
    }
  })
  const isTriggered = item => triggeredItems.some(t => t.key === item.key && (!t.direction || !item.direction || t.direction === item.direction))
  // The forecast builder already checks the base/target dates and availability.
  // It must not turn a stale/invalid target into a positive badge.
  const source = detail.nextDayForecast || {}
  const dateKey = value => String(value || '').replace(/-/g, '')
  const stopDate = dateKey(axis.suspension?.startDate), baseDate = dateKey(source.baseTradeDate), targetDate = dateKey(source.targetTradeDate)
  const historicalForecast = suspended && /^\d{8}$/.test(stopDate) && /^\d{8}$/.test(baseDate)
    && source.available === true && baseDate < stopDate && targetDate > baseDate
  const forecastUsable = !stale && !terminated && !ipo && (historicalForecast || (!suspended && forecast.summaryTone !== 'unknown'))
  if (forecastUsable) {
    for (const item of detail.nextDayForecast?.available === true ? detail.nextDayForecast.rules || [] : []) {
      const rule = RULES.find(rule => rule.key === item.ruleKey)
      if (!rule || item.direction !== 'up' || (rule.key === 'ordinary_3d' && (ignoreOrdinary || !eligibleOrdinary)) || isTriggered({ key: rule.key, direction: item.direction })) continue
      riskItems.push({ ...rule, direction: item.direction || '', source: historicalForecast ? 'historical-forecast' : 'forecast', text: String(item.rule || rule.title) })
    }
  }
  const available = signals.marketDataAvailable !== false && axis.marketDataState !== 'unavailable' && detail.dataQuality?.isComplete !== false
  const incomplete = stale || !available || context.unknown || signals.monitoringUnknown || axis.tradingState === 'unknown'
    || warnings.length !== 4 || warnings.some(item => item.tone === 'unknown') || forecast.summaryTone === 'unknown'
  const badges = []
  if (terminated) badges.push(badge('terminated'))
  else if (suspended) badges.push(badge('suspended'))
  if (!terminated && delisting) badges.push(badge('delisting'))
  if (!terminated && !delisting && ipo) badges.push(badge('not-applicable'))
  if (regulated) badges.push(badge('regulated'))
  if (triggeredItems.length) badges.push(badge('triggered', suspended))
  // Use the actual metric labels/colors, rather than a generic risk pill.
  // Deduplicate a rule that appears in both current and forecast evidence.
  for (const rule of RULES) {
    if (!riskItems.some(item => item.key === rule.key)) continue
    const metric = warnings.find((item, index) => ruleFor(item, index)?.key === rule.key) || {}
    const tone = ['warning', 'severe'].includes(metric.labelTone) ? metric.labelTone
      : rule.key === 'ordinary_3d' ? 'warning' : 'severe'
    badges.push({ key: 'risk-' + rule.key, state: 'risk', ruleKey: rule.key,
      label: rule.title + (suspended ? '·停牌前' : ''), tone })
  }
  // Unknown is a fallback, never an extra pill beside confirmed states.
  // Missing data remains explicit in each affected metric and explanation.
  if (!badges.length) badges.push(badge(incomplete ? 'unknown' : 'safe'))
  const primary = badges[0]
  const statusClass = triggeredItems.length ? 'current-triggered' : badges.some(b => ['regulated', 'delisting'].includes(b.state))
    ? 'monitoring' : ['suspended', 'terminated'].includes(primary.state) ? 'severe'
      : primary.tone === 'unknown' ? 'neutral' : primary.tone
  return { ...primary, statusClass, badges, triggeredItems, riskItems, incomplete, suspended, terminated, regulated, delisting }
}

function tradingDescription(state = {}) {
  if (state.tradingState === 'terminated') return '已确认终止上市，不再提供当前交易报价；四项保留最后确认的历史数据。'
  if (state.tradingState !== 'suspended') return ''
  const info = state.suspension || {}, day = displayDate(info.startDate), resume = displayDate(info.expectedResumeDate)
  const first = day ? `自 ${day} 开始停牌${resume ? `，公告预计 ${resume} 复牌` : ''}` : '已确认停牌'
  return `${first}\n${info.reason ? `停牌原因：${info.reason}` : '停牌原因暂未获取'}`
}

function stockExplanation(detail, signals, status) {
  const context = [], calculation = [], data = []
  const date = displayDate(detail.tradeDate), applicability = detail.ruleApplicability || {}
  if (status.suspended || status.terminated) context.push(...tradingDescription(detail.stockState).split('\n'))
  if (status.delisting) context.push('当前处于已确认的退市整理期，交易安排及预计最后交易日以公告为准。')
  if (status.badges.some(b => b.state === 'not-applicable')) context.push(applicability.message || '当前处于新股无涨跌幅限制期间，四项常规预警及模拟计算暂不适用。')
  const prefix = status.suspended ? `停牌前最后确认${date ? '（' + date + '）' : ''}`
    : status.terminated ? `最后确认历史数据${date ? '（' + date + '）' : ''}` : '当前规则计算'
  if (status.triggeredItems.length) calculation.push(`${prefix}已触发：${status.triggeredItems.map(item => item.text).join('；')}。`)
  const historicalRisk = status.riskItems.filter(item => item.source === 'historical-forecast')
  if (historicalRisk.length) calculation.push(`停牌前测算记录（基于${displayDate(detail.nextDayForecast.baseTradeDate)}，原目标${displayDate(detail.nextDayForecast.targetTradeDate)}）：${historicalRisk.map(item => measurementText(item.text)).join('；')}。停牌期间不作为当前可交易测算。`)
  if (status.triggeredItems.length && !status.suspended && !status.terminated) calculation.push('计算达到阈值不等于公告已认定，监管状态以有效公告为准。')
  if (status.incomplete) {
    const unknowns = (signals.warnings || []).filter(item => item.tone === 'unknown' && item.availability !== 'not_applicable')
    for (const item of unknowns) data.push(`${item.title}：${item.remainingText || '数据暂不可判定'}。`)
    if (signals.monitoringUnknown) data.push('部分监管记录日期无法确认，请以公告为准。')
    if (detail.stockState?.tradingState === 'unknown') data.push(detail.stockState.tradingStateReason || '当前交易状态尚未确认。')
    if (!data.length && applicability.applicable !== false) data.push(detail.dataQuality?.message || '部分行情或规则数据暂不可用，已确认结果保留。')
  }
  const source = detail.nextDayForecast || {}, forecast = signals.forecast || {}
  const target = displayDate(source.targetTradeDate), base = displayDate(source.baseTradeDate)
  const showForecast = !status.suspended && !status.terminated && applicability.applicable !== false
  const rules = (source.rules || []).filter(item => item.direction === 'up'
    && (item.ruleKey !== 'ordinary_3d' || status.regulated || status.delisting))
  const usable = showForecast && forecast.summaryTone !== 'unknown' && source.available === true && target && base
  const period = String(source.targetTradeDate || '').replace(/-/g, '') > businessDateKey().replace(/-/g, '') ? '次日' : '当日'
  const ruleText = [...new Set(rules.map(item => measurementText(item.rule || RULES.find(rule => rule.key === item.ruleKey)?.title)).filter(Boolean))].join('；')
  return { context, calculation, data,
    // Restore3.0.1's plain two-line explanation, while keeping the latest
    // upward-only scope and availability checks. No promise of regulation.
    forecastTitle: showForecast && target && base
      ? `按 ${String(source.baseTradeDate).replace(/-/g, '')} 收盘数据测算 ${String(source.targetTradeDate).replace(/-/g, '')}`
      : showForecast ? '次日测算' : '',
    forecastLine: '',
    forecastText: !showForecast ? '' : !usable ? '次日测算暂不可用'
      : rules.length ? `${period}可能达到阈值：${ruleText}` : '未发现下一交易日可达到阈值的规则' }

}
module.exports = { stockStatus, stockExplanation, tradingDescription, displayDate, isDelistingPeriod, currentMonitoringRecords, monitoringRecordsContext }
