const assert = require('node:assert/strict')
const { stockStatus, stockExplanation, tradingDescription } = require('./stock-status')
const { summarize } = require('./watchlist')
const base = { stockState: { tradingState: 'normal' }, change: '+3.00%' }
const warnings = ['3日', '同向', '10日', '30日'].map(title => ({ title, tone: 'safe', labelTone: 'base', currentText: '0%', progress: 0 }))
const signals = { warnings, marketDataAvailable: true, forecast: { summaryTone: 'safe' } }
const fact = changes => ({ riskTone: 'ordinary', active: true, monitorStartDate: '20200101', monitorEndDate: '20991231', ...changes })
const check = (detail, expected, override = {}) => assert.equal(stockStatus(detail, { ...signals, ...override }).state, expected)
check(base, 'safe')
assert.equal(stockStatus(base, signals).label, '无异动')
check(base, 'safe', { warnings: warnings.map((w, i) => i === 0 ? { ...w, tone: 'triggered', upTriggered: true } : w) })
check(base, 'safe', { forecast: { summaryTone: 'warning' } })
check(base, 'safe', { forecast: { summaryTone: 'risk' } }) // No generic tone may invent an upward candidate.
check(base, 'safe', { warnings: warnings.map((w, i) => i === 3 ? { ...w, tone: 'triggered', downTriggered: true } : w) })
check({ ...base, monitoringRecords: [fact({})] }, 'regulated')
check({ ...base, monitoringRecords: [fact({ active: false })] }, 'safe')
check({ ...base, monitoringRecords: [fact({ confirmedPendingStart: true })] }, 'safe')
check({ ...base, stockState: { tradingState: 'suspended' }, monitoringRecords: [fact({})] }, 'suspended')
check({ ...base, stockState: { tradingState: 'terminated' } }, 'terminated')
check({ ...base, monitoringRecords: [fact({ riskTone: 'delisting-warning', monitorType: '退市整理期' })] }, 'delisting')
check({ ...base, stockState: { tradingState: 'suspended' }, monitoringRecords: [fact({ riskTone: 'delisting-warning', monitorType: '退市整理期' })] }, 'suspended')
check({ ...base, stockState: { tradingState: 'unknown' } }, 'unknown')
check({ ...base, dataQuality: { isComplete: false } }, 'unknown')
check({ ...base, ruleApplicability: { applicable: false } }, 'not-applicable')
assert.equal(stockStatus({ ...base, ruleApplicability: { applicable: false } }, signals).label, '新股')
assert.equal(stockStatus({ ...base, stockState: { tradingState: 'unknown' } }, signals).label, '未知')
assert.equal(require('./watchlist').card({ ts_code: '600825.SH', symbol: '600825', name: '测试' }).label, '未知')
assert.equal(require('./watchlist').card({ ts_code: '600825.SH', symbol: '600825', name: '测试' }, { state: 'not-applicable', change: '—', metrics: [] }).label, '新股')
const paused = { ...base, stockState: { tradingState: 'suspended', suspension: { startDate: '20261201', reason: '筹划重大事项' } } }
const summary = summarize(paused, signals)
assert.equal(summary.state, 'suspended'); assert.equal(summary.change, '—')
assert.deepEqual(summary.metrics, summarize(base, signals).metrics, 'suspension does not erase or invent the four metrics')
assert(tradingDescription(paused.stockState).includes('2026-12-01'))
assert.equal(tradingDescription(paused.stockState).split('\n').length,2)
assert(!tradingDescription(paused.stockState).includes('实际复牌以公告为准'))
assert(tradingDescription(paused.stockState).includes('筹划重大事项'))
assert(tradingDescription({ tradingState: 'suspended' }).includes('原因暂未获取'))
assert.equal(stockStatus(base, signals, { stale: true }).state, 'unknown')

check({ ...base, stockState: { tradingState: 'normal', regulatoryState: 'ordinary-warning', facts: [{riskTone:'ordinary-abnormality'}] }, monitoringRecords: [] }, 'safe')
check({ ...base, stockState: { tradingState: 'normal', regulatoryState: 'ordinary-warning' }, monitoringRecords: [fact({ riskTone: 'ordinary-abnormality' })] }, 'safe')
check({ ...base, monitoringRecords: [fact({ monitorEndDate: '20200102', active: true })] }, 'safe')
check({ ...base, ts_code: '600410.SH', monitoringRecords: [fact({ ts_code: '600825.SH' })] }, 'safe')
check({ ...base, monitoringRecords: [{ riskTone: 'ordinary', active: true }] }, 'unknown')
check({ ...base, monitoringRecords: [fact({ monitorEndDate: '20991301' })] }, 'unknown')
console.log('stock display policy tests passed: ordinary-only safe, severe risk/trigger, facts, suspension/delisting priority, unknown/IPO, quote masking and retained metrics')

// The approved overlap matrix: known results never disappear behind regulation/partial data.
const actualWarnings = ['3 日偏离', '10 日同向', '10 日偏离', '30 日偏离'].map(title => ({ title, tone: 'safe', value: '+1%', currentText: '+1%', progress: 1 }))
const actualSignals = { ...signals, warnings: actualWarnings }
const labels = (detail = {}, changes = {}) => stockStatus({ ...base, ...detail }, { ...actualSignals, ...changes }).badges.map(b => b.label)
const monitorDetail = { monitoringRecords: [fact({})] }
const changeWarning = (index, changes) => actualWarnings.map((w, i) => i === index ? { ...w, ...changes } : w)
const ordinaryWarning = changeWarning(0, { tone: 'warning' })
const ordinaryTrigger = changeWarning(0, { tone: 'triggered', upTriggered: true })
const severeTrigger = changeWarning(2, { tone: 'triggered', upTriggered: true })
assert.deepEqual(labels(), ['无异动'])
assert.deepEqual(labels({}, { warnings: ordinaryWarning }), ['无异动'])
assert.deepEqual(labels(monitorDetail), ['监管中'])
assert.deepEqual(labels(monitorDetail, { warnings: ordinaryWarning }), ['监管中', '3 日偏离'])
assert.deepEqual(labels(monitorDetail, { warnings: ordinaryTrigger }), ['监管中', '触发'])
assert.deepEqual(labels({}, { warnings: ordinaryTrigger }), ['无异动'])
const forecast = { available: true, baseTradeDate: '20261201', targetTradeDate: '20261202', rules: [{ ruleKey: 'severe_30d', direction: 'up', rule: '30日上涨测算候选' }] }
assert.deepEqual(labels({ nextDayForecast: forecast }, { warnings: severeTrigger }), ['触发', '30 日偏离'])
assert.deepEqual(labels({ ...monitorDetail, nextDayForecast: forecast }, { warnings: severeTrigger }), ['监管中', '触发', '30 日偏离'])
assert.deepEqual(labels({ nextDayForecast: { ...forecast, rules: [{ ruleKey: 'severe_10d', direction: 'up', rule: '同项候选' }] } }, { warnings: severeTrigger }), ['触发'])
assert.deepEqual(labels({}, { warnings: severeTrigger.map((w, i) => i === 1 ? { ...w, tone: 'unknown' } : w), forecast: { summaryTone: 'unknown' } }), ['触发'])
assert.deepEqual(labels(monitorDetail, { warnings: severeTrigger.map((w, i) => i === 1 ? { ...w, tone: 'unknown' } : w) }), ['监管中', '触发'])
assert.deepEqual(labels({ ...monitorDetail, ruleApplicability: { applicable: false } }), ['新股', '监管中'])
assert.deepEqual(labels({ ...monitorDetail, stockState: { tradingState: 'suspended' } }, { warnings: severeTrigger }), ['停牌', '监管中', '触发·停牌前'])
const s = stockStatus(base, { ...actualSignals, warnings: severeTrigger.map((w, i) => i === 1 ? { ...w, tone: 'unknown' } : w) })
assert(stockExplanation(base, { ...actualSignals, warnings: severeTrigger.map((w, i) => i === 1 ? { ...w, tone: 'unknown' } : w) }, s).data.some(line => line.includes('10 日同向')))
assert(!tradingDescription({ tradingState: 'suspended' }).includes('3个交易日'), 'no invented generic three-day suspension')
assert(!tradingDescription({ tradingState: 'suspended', suspension: { expectedTradingDays: 3 } }).includes('3个交易日'))
assert.equal(require('./watchlist').summarize({ ...monitorDetail, nextDayForecast: forecast }, { ...actualSignals, warnings: severeTrigger }).badges.length, 3)
const card = require('./watchlist').card({ name: '华东重机', ts_code: '002685.SZ', symbol: '002685' }, require('./watchlist').summarize({ ...monitorDetail, nextDayForecast: forecast }, { ...actualSignals, warnings: severeTrigger }))
assert.deepEqual(card.badges.map(b => b.label), ['监管中', '触发', '30 日偏离'])
assert(card.accessibility.includes('监管中、触发、30 日偏离'))
console.log('overlap matrix tests passed: regulation/trigger/risk coexist, ordinary threshold touch, unknown fallback only, suspension history, IPO and card parity')

const ipoDetail = { ...base, ruleApplicability: { applicable: false } }
const ipoSignals = { ...signals, warnings: warnings.map(w => ({ ...w, availability: 'not_applicable', tone: 'unknown' })) }
assert.deepEqual(stockExplanation(ipoDetail, ipoSignals, stockStatus(ipoDetail, ipoSignals)).data, [], 'known IPO inapplicability is not four data failures')
check({ ...base, monitoringRecords: [fact({ riskTone: 'delisting-warning', monitorType: '退市整理期的风险警示' })] }, 'regulated')
const pausedHistorical = { ...base, nextDayForecast: forecast, stockState: { tradingState: 'suspended', suspension: { startDate: '20261202' } } }
const historicalStatus = stockStatus(pausedHistorical, { ...actualSignals, forecast: { summaryTone: 'unknown' } })
assert.deepEqual(historicalStatus.badges.map(b => b.label), ['停牌', '30 日偏离·停牌前'])
assert(stockExplanation(pausedHistorical, actualSignals, historicalStatus).calculation.some(line => line.includes('原目标2026-12-02')))
assert.equal(stockExplanation(pausedHistorical, actualSignals, historicalStatus).forecastTitle, '')
// Under active regulation only upward touches produce the stock trigger pill.
const regulatedDown = { ...monitorDetail, warnings: actualWarnings.map((w, i) => i === 2 ? { ...w, downTriggered: true, downValue: '-51%' } : w) }
const regulatedDownSignals = { ...actualSignals, warnings: regulatedDown.warnings.map((w, i) => i === 2 ? { ...w, tone: 'triggered' } : w) }
assert.deepEqual(stockStatus(regulatedDown, regulatedDownSignals).badges.map(b => b.label), ['监管中'])
assert.equal(require('./watchlist').summarize(regulatedDown, regulatedDownSignals).triggered, false)
assert(!stockExplanation(regulatedDown, regulatedDownSignals, stockStatus(regulatedDown, regulatedDownSignals)).calculation.some(line => line.includes('已触发')))
const twoDirections = { ...regulatedDown, warnings: regulatedDown.warnings.map((w, i) => i === 2 ? { ...w, upTriggered: true } : w) }
assert.deepEqual(stockStatus(twoDirections, { ...regulatedDownSignals, warnings: twoDirections.warnings }).triggeredItems.map(item => item.direction), ['up'])
const downCount = actualWarnings.map((w, i) => i === 1 ? { ...w, up: 0, down: 4, countLimit: 4, tone: 'triggered' } : w)
assert.deepEqual(labels(monitorDetail, { warnings: downCount }), ['监管中'])
assert.deepEqual(labels({}, { warnings: downCount }), ['无异动'])
assert.deepEqual(labels({ ...monitorDetail, nextDayForecast: forecast }, regulatedDownSignals), ['监管中', '30 日偏离'])
assert.deepEqual(stockStatus(regulatedDown, { ...regulatedDownSignals, forecast: { currentTriggered: true, summaryTone: 'risk' } }).badges.map(b => b.label), ['监管中'], 'suppressed downward trigger cannot fall back to a generic risk capsule')

// 2026-12-02 local acceptance corrections: upward summaries, unchanged metrics.
const rawDown = { ...base, warnings: actualWarnings.map((w, i) => i === 2
  ? { ...w, downTriggered: true, downValue: '-55%', upValue: '+0%', upThreshold: 100 } : w) }
const downSignals = { ...actualSignals, warnings: rawDown.warnings.map((w, i) => i === 2 ? { ...w, tone: 'triggered' } : w) }
const before = JSON.stringify(rawDown.warnings)
assert.deepEqual(stockStatus(rawDown, downSignals).badges.map(b => b.label), ['无异动'])
assert.deepEqual(stockExplanation(rawDown, downSignals, stockStatus(rawDown, downSignals)).calculation, [])
assert.equal(JSON.stringify(rawDown.warnings), before, 'summary filtering cannot mutate downward metrics')
assert.deepEqual(labels({ nextDayForecast: { ...forecast, rules: [{ ruleKey: 'severe_30d', direction: 'down', rule: '下跌测算' }] } }), ['无异动'])
assert.deepEqual(summarize(base, { ...actualSignals, warnings: ordinaryTrigger }).badges.map(b => b.label), ['无异动'])
assert.deepEqual(summarize(monitorDetail, { ...actualSignals, warnings: ordinaryTrigger }).badges.map(b => b.label), ['监管中'])
assert.deepEqual(summarize(monitorDetail, { ...actualSignals, warnings: ordinaryWarning }).badges.map(b => b.label), ['监管中'])
assert.deepEqual(summarize({ ...monitorDetail, nextDayForecast: { ...forecast, rules: [{ ruleKey: 'ordinary_3d', direction: 'up', rule: '3日普通候选' }] } }, actualSignals).badges.map(b => b.label), ['监管中'])
const dateForecast = { ...base, nextDayForecast: { ...forecast, targetTradeDate: '20991202' } }
const explanation = stockExplanation(dateForecast, actualSignals, stockStatus(dateForecast, actualSignals))
assert.equal(explanation.forecastTitle, '按 20261201 收盘数据测算 20991202')
assert.equal(explanation.forecastLine, '')
assert.equal(explanation.forecastText, '次日可能达到阈值：30日上涨测算候选')
const safeForecast = { ...dateForecast, nextDayForecast: { ...dateForecast.nextDayForecast, rules: [] } }
const safeExplanation = stockExplanation(safeForecast, actualSignals, stockStatus(safeForecast, actualSignals))
assert.deepEqual(safeExplanation.calculation, [])
assert.equal(safeExplanation.forecastText, '未发现下一交易日可达到阈值的规则')
const regulatedForecast = { ...safeForecast, ...monitorDetail }
const regulatedExplanation = stockExplanation(regulatedForecast, { ...actualSignals, warnings: ordinaryWarning }, stockStatus(regulatedForecast, { ...actualSignals, warnings: ordinaryWarning }))
assert.deepEqual(regulatedExplanation.calculation, [])
assert(!JSON.stringify(regulatedExplanation).includes('当前预警'))
assert.equal(regulatedExplanation.forecastText, '未发现下一交易日可达到阈值的规则')
console.log('local acceptance display corrections passed: upward-only, watchlist ignores3d, compact two-line forecasts and immutable four metrics')

// Specific metric pills inherit warning colors and remain deduplicated.
const namedDetail = { ...base, nextDayForecast: { ...forecast, rules: [
  { ruleKey: 'severe_10d', direction: 'up', rule: '10日候选' },
  { ruleKey: 'severe_30d', direction: 'up', rule: '30日候选' }
] } }
const namedSignals = { ...actualSignals, warnings: actualWarnings.map((w,i) => ({...w, labelTone:i>=2?'severe':'base'})) }
const namedStatus = stockStatus(namedDetail, namedSignals)
assert.deepEqual(namedStatus.badges.map(b=>b.label), ['10 日偏离','30 日偏离'])
assert(namedStatus.badges.every(b=>b.tone==='severe' && b.ruleKey && b.key))
assert.equal(new Set(namedStatus.badges.map(b=>b.key)).size,2,'same state still needs unique render keys')
const bothSources = { ...namedDetail, warnings: actualWarnings.map((w,i)=>i===2?{...w,upValue:'+75%',upThreshold:100}:w) }
assert.equal(stockStatus(bothSources,namedSignals).badges.filter(b=>b.ruleKey==='severe_10d').length,1)
const warningMetric = { ...actualSignals,warnings:ordinaryWarning.map((w,i)=>i===0?{...w,labelTone:'warning'}:w) }
assert.equal(stockStatus(monitorDetail, warningMetric).badges.find(b=>b.ruleKey==='ordinary_3d').tone,'warning')
assert(!stockStatus(namedDetail,namedSignals).badges.some(b=>b.label==='风险'))
