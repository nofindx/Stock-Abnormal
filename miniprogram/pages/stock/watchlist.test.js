const assert = require('node:assert/strict')
const api = require('../../utils/api')
const watchlist = require('../../utils/watchlist')
api.refreshWatchlistDetails = undefined // Exercise the347 compatibility path; batch has a dedicated test.
const NativeDate = Date
let clock = NativeDate.parse('2026-11-30T10:00:00+08:00')
global.Date = class extends NativeDate {
  constructor(...args) { super(...(args.length ? args : [clock])) }
  static now() { return clock }
}

const saved = new Map()
const toasts = []
global.wx = {
  getStorageSync: key => saved.get(key),
  setStorageSync: (key, value) => { saved.set(key, value) },
  showToast: ({ title }) => toasts.push(title)
}
let pageDefinition
global.Page = definition => { pageDefinition = definition }

function stock(number) {
  const symbol = String(number).padStart(6, '0')
  return { ts_code: `${symbol}.SZ`, name: '测试股票', symbol }
}

async function run() {
  let active = 0
  let peak = 0
  const reads = []
  let fail = false
  let realtimeAllowed = false
  const refreshes = []
  let refreshHandler = async () => {
    if (fail) throw new Error('测试刷新不可用')
    return { warnings: [], change: '+1.20%', realtimeRefreshAllowed: realtimeAllowed }
  }
  api.refreshStockDetail = (code, previous, options) => {
    refreshes.push({ code, previous, options })
    return refreshHandler(code, previous, options)
  }
  api.getStockDetail = async code => {
    active++
    peak = Math.max(active, peak)
    reads.push(code)
    await new Promise(resolve => setImmediate(resolve))
    active--
    if (fail) throw new Error('测试报价不可用')
    return { ts_code: code, warnings: [], change: '+1.20%', realtimeRefreshAllowed: realtimeAllowed }
  }
  require('./index')
  const page = {
    ...pageDefinition,
    data: { ...pageDefinition.data },
    setData(values) { Object.assign(this.data, values) }
  }
  saved.set('stockWatchlist', [stock(1), stock(1), { ts_code: 'invalid' }, stock(2), stock(3)])
  page._watchlist = watchlist.read()
  page.syncWatchlist()
  assert.equal(page.data.watchlistItems.length, 3)
  assert.equal(page.data.watchlistLimit, 8)
  saved.set('stockWatchlist', Array.from({ length: 20 }, (_, index) => stock(index + 1)))
  assert.equal(watchlist.read().length, 8, 'older longer lists use the first eight in saved order')
  watchlist.save(Array.from({ length: 20 }, (_, index) => stock(index + 1)))
  assert.equal(saved.get('stockWatchlist').length, 8, 'writes enforce the same cap')

  const first = page.loadWatchlist()
  assert.equal(page.refreshWatchlist(), first, 'manual tap during a refresh reuses that run')
  await first
  assert.equal(peak, 2)
  assert.equal(reads.length, 3)
  assert.equal(page.data.watchlistItems[0].change, '+1.20%')
  assert.equal(page.data.watchlistItems[0].label, '未知', 'incomplete warnings are not safe')
  await page.loadWatchlist()
  assert.equal(reads.length, 3, 'returning to the list uses its same-session results')

  fail = true
  await page.refreshWatchlist()
  assert.equal(page.data.watchlistItems[0].change, '+1.20%', 'manual failure keeps the last quote')
  assert.equal(page.data.watchlistRefreshing, false)
  assert.match(toasts.at(-1), /刷新失败/)

  page._watchlist = Array.from({ length: 8 }, (_, index) => stock(index + 1))
  page.setData({ detail: stock(21), selected: stock(21) })
  page.toggleWatchlist()
  assert.equal(page._watchlist.length, 8)
  assert.match(toasts.at(-1), /最多添加 8/)
  page.setData({ detail: stock(1), selected: stock(1) })
  page.toggleWatchlist()
  assert.equal(watchlist.read().length, 7)
  page.setData({ detail: stock(21), selected: stock(21) })
  page.toggleWatchlist()
  assert.equal(watchlist.read().length, 8)
  assert.deepEqual(Object.keys(watchlist.read().at(-1)).sort(), ['name', 'symbol', 'ts_code'])
  assert.equal(page.data.selectedIsWatched, true)

  const metric = ['3 日偏离', '10 日同向', '10 日偏离', '30 日偏离'].map(title => ({
    title, currentText: '+15.00%', progress: 75, tone: 'safe', labelTone: 'base', target: '阈值 +20%'
  }))
  metric[1] = { ...metric[1], count: 2, countLimit: 3, countDirection: 'down', currentText: '2次下跌', target: '阈值 3次' }
  const currentFact = changes => ({ riskTone: 'ordinary', monitorStartDate: '20200101', monitorEndDate: '20991231', ...changes })
  const signals = { monitoring: null, forecast: { summaryTone: 'safe' }, warnings: metric, marketDataAvailable: true }
  const summary = watchlist.summarize({ change: '−2.31%' }, signals)
  assert.equal(summary.state, 'safe')
  assert.equal(summary.metrics[1].value, '2/3')
  assert.equal(summary.metrics[1].direction, '跌')
  assert.deepEqual(summary.metrics[1].ticks.map(tick => tick.filled), [true, true, false])
  assert.equal(watchlist.summarize({}, signals, { stale: true }).state, 'unknown')
  assert.equal(watchlist.summarize({}, { ...signals, monitoring: currentFact({}) }, { stale: true }).state, 'regulated')
  const triggerSignals = { ...signals, warnings: metric.map((warning, index) => index === 2 ? { ...warning, tone: 'triggered', upTriggered: true } : warning) }
  const triggered = watchlist.summarize({}, triggerSignals)
  assert.equal(watchlist.card(stock(1), triggered).label, '触发')
  assert.equal(triggered.triggered, true)
  assert.equal(watchlist.summarize({}, { ...signals, forecast: { summaryTone: 'risk' } }).state, 'safe')
  assert.equal(watchlist.summarize({}, { ...triggerSignals, monitoring: currentFact({}) }).state, 'regulated')
  assert.equal(watchlist.summarize({}, triggerSignals, { stale: true }).triggered, false)

  // Separate controller caches must still publish the same complete badge group.
  const parent = { _watchlist: [stock(1)], _watchlistSummaries: new Map(),
    ensureStockCacheScope() {}, syncWatchlist() { this.lastSummary = this._watchlistSummaries.get(stock(1).ts_code) } }
  const previousWatchlist = page._watchlist
  page._watchlist = [stock(1)]
  page._secondaryRoot = parent
  page.saveWatchlistSummary(stock(1).ts_code, { ...stock(1), monitoringRecords: [currentFact({})] }, triggerSignals)
  assert.deepEqual(parent.lastSummary.badges.map(b => b.label), ['监管中', '触发'])
  assert.notEqual(parent._watchlistSummaries, page._watchlistSummaries, 'controller cache instances are deliberately separate')
  parent._watchlist = []
  page.saveWatchlistSummary(stock(1).ts_code, { ...stock(1), monitoringRecords: [currentFact({})] }, triggerSignals)
  assert.deepEqual(parent._watchlistSummaries.get(stock(1).ts_code).badges.map(b => b.label), ['监管中', '触发'], 'a just-added stock publishes before hidden Home reloads its local list')
  delete page._secondaryRoot
  page._watchlist = previousWatchlist

  const fontCard = change => watchlist.card(stock(1), { state: 'safe', change, metrics: [] })
  assert.equal(fontCard('+10.00%').changeFontSize, 24)
  assert.equal(fontCard('-10.00%').changeFontSize, 24)
  assert.equal(fontCard('+100.00%').changeFontSize, 21)
  assert.equal(fontCard('-999.99%').changeFontSize, 21)
  assert.equal(fontCard('—').changeFontSize, 24)
  assert.equal(fontCard('+12345.67%').change, '+12345.67%', 'font fitting never truncates or rewrites the quote')

  const ordinaryOnly = { ...signals, warnings: metric.map((warning, index) => index === 0 ? { ...warning, tone: 'triggered', upTriggered: true } : warning) }
  assert.equal(watchlist.summarize({}, ordinaryOnly).state, 'safe', 'watchlist ignores ordinary3d even at its threshold')
  assert.equal(watchlist.summarize({}, ordinaryOnly).triggered, false)
  assert.equal(watchlist.summarize({}, { ...ordinaryOnly, monitoring: currentFact({}) }).triggered, false)
  assert.equal(watchlist.summarize({}, { ...ordinaryOnly, monitoring: currentFact({ riskTone: 'severe-10d' }) }).triggered, false)
  const mixedFacts = { monitoringRecords: [currentFact({}), currentFact({ riskTone: 'severe-30d', active: true })] }
  assert.equal(watchlist.summarize(mixedFacts, { ...ordinaryOnly, monitoring: currentFact({}) }).triggered, false, 'another valid severe fact still grants ordinary eligibility')
  assert.equal(watchlist.summarize({ monitoringRecords: [{ riskTone: 'severe-10d', confirmedPendingStart: true }] }, ordinaryOnly).triggered, false)
  assert.equal(watchlist.summarize({ monitoringRecords: [{ riskTone: 'severe-10d', active: false }] }, ordinaryOnly).triggered, false)
  const downwardOnly = { ...signals, warnings: metric.map((warning, index) => index === 2 ? { ...warning, tone: 'triggered', downTriggered: true } : warning) }
  assert.equal(watchlist.summarize({}, downwardOnly).triggered, false, 'stock status includes actual downward touches independently of upward prediction eligibility')

  page._watchlist = [stock(1), stock(2), stock(3)]
  watchlist.save(page._watchlist)
  page.openWatchActions({ currentTarget: { dataset: { code: stock(2).ts_code } }, touches: [{ clientX: 210, clientY: 350 }] })
  assert.equal(page.data.watchMenu.code, stock(2).ts_code)
  assert.equal('top' in page.data.watchMenu, false, 'menu is anchored inside its card, with no viewport coordinates')
  page.closeWatchActions()
  const openMenu = code => page.openWatchActions({ currentTarget: { dataset: { code } } })
  const act = action => page.applyWatchAction({ currentTarget: { dataset: { action } } })
  openMenu(stock(1).ts_code)
  assert.equal(page.data.watchMenu.first, true)
  act('up')
  assert.deepEqual(page._watchlist, [stock(1), stock(2), stock(3)], 'first cannot move up')
  page.closeWatchActions()
  openMenu(stock(3).ts_code)
  assert.equal(page.data.watchMenu.last, true)
  act('down')
  assert.deepEqual(watchlist.read(), [stock(1), stock(2), stock(3)], 'last cannot move down')
  act('up')
  assert.deepEqual(watchlist.read(), [stock(1), stock(3), stock(2)])
  assert.equal(page.data.watchMenu, null)
  openMenu(stock(1).ts_code)
  act('down')
  assert.deepEqual(watchlist.read(), [stock(3), stock(1), stock(2)])
  const write = wx.setStorageSync
  wx.setStorageSync = () => { throw new Error('full') }
  openMenu(stock(1).ts_code)
  act('delete')
  assert.deepEqual(page._watchlist, [stock(3), stock(1), stock(2)], 'write failure keeps membership/order')
  assert.equal(page.data.watchMenu.code, stock(1).ts_code, 'failed operation stays available for retry')
  wx.setStorageSync = write
  page.setData({ selected: stock(1), detail: stock(1) })
  page.syncWatchlist()
  assert.equal(page.data.selectedIsWatched, true)
  act('delete')
  assert.deepEqual(watchlist.read(), [stock(3), stock(2)])
  assert.equal(page.data.selectedIsWatched, false, 'list deletion synchronizes the detail toggle')
  assert.equal(page.data.detail.ts_code, stock(1).ts_code, 'deletion leaves the detail itself intact')
  assert.equal(page.data.watchMenu, null)

  page._watchlist = [stock(1)]
  page.setData({ selected: null, detail: null })
  page._watchlistSummaries.clear()
  page._stockViews.clear()
  fail = false
  realtimeAllowed = true
  const quoteStart = refreshes.length
  await page.loadWatchlist()
  assert.equal(refreshes.length, quoteStart + 1)
  assert.equal(refreshes.at(-1).options.reuseContext, true, 'first-open S2 reuses just-read S1')
  const readCount = reads.length
  let finishQuote
  refreshHandler = async (code, previous, options) => {
    assert.notEqual(options.reuseContext, true, 'manual refresh must reacquire the published S1')
    options.onS1({ ts_code: code, warnings: [], change: '+2.00%' })
    return new Promise(resolve => { finishQuote = resolve })
  }
  const refreshing = page.refreshWatchlist()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(reads.length, readCount, 'manual uses the shared refresh helper without a duplicate S1 request')
  assert.equal(page.data.watchlistItems[0].change, '+1.20%', 'manual refresh retains the previous display instead of flashing the S1 close while S2 is pending')
  assert.equal(page.data.watchlistRefreshing, true)
  finishQuote({ ts_code: stock(1).ts_code, warnings: [], change: '+3.00%' })
  await refreshing
  assert.equal(page.data.watchlistItems[0].change, '+3.00%')
  assert.equal(page.data.watchlistRefreshing, false)

  // A failed quote request returns the new S1, not an indefinitely old live
  // card. Rendering waits for that final outcome in the compatibility path too.
  const failureRun = page.refreshWatchlist()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(page.data.watchlistItems[0].change, '+3.00%')
  finishQuote({ ts_code: stock(1).ts_code, warnings: [], change: '+2.00%', refresh_state: 'failed', result_state: 'stale' })
  await failureRun
  assert.equal(page.data.watchlistItems[0].change, '+2.00%')
  assert.equal(page.data.watchlistItems[0].state, 'unknown')

  // Backend availability decides whether S2 runs, including after close.
  await page.checkTimeBoundary()
  clock = NativeDate.parse('2026-11-30T16:00:00+08:00')
  const afterCloseQuotes = refreshes.length
  await page.checkTimeBoundary()
  assert.equal(refreshes.length, afterCloseQuotes, 'time-boundary transition replaces S1 only, like prediction')
  refreshHandler = async code => ({ ts_code: code, warnings: [], change: '+4.00%' })
  await page.refreshWatchlist()
  assert.equal(refreshes.length, afterCloseQuotes + 1, 'after-close manual refresh still uses the shared latest-data helper')
  assert.equal(page.data.watchlistItems[0].change, '+4.00%')
  const beforeReturn = refreshes.length
  await page.loadWatchlist()
  assert.equal(refreshes.length, beforeReturn, 'returning uses current-boundary results')

  // Dismissal intentionally keeps the search text. It must not disable the
  // still-visible watchlist's next-day read or pull-to-refresh.
  page.setData({ query: '真视通', selected: null, detail: null })
  clock = NativeDate.parse('2026-12-01T09:16:00+08:00')
  const beforeSearchBoundary = reads.length, beforeBoundaryQuotes = refreshes.length
  await page.checkTimeBoundary()
  assert.equal(reads.length, beforeSearchBoundary + 1, 'a retained search query cannot block visible watchlist S1 at the next business phase')
  assert.equal(refreshes.length, beforeBoundaryQuotes, 'boundary still reads S1 only while search text is retained')
  let pullStopped = 0
  wx.stopPullDownRefresh = () => { pullStopped++ }
  page._secondaryEntries = []
  await page.onPullDownRefresh()
  assert.equal(refreshes.length, beforeBoundaryQuotes + 1, 'watchlist pull refresh works with a retained search query')
  assert.equal(pullStopped, 1)
  assert.equal(page.data.query, '真视通', 'refresh preserves the search input')

  let finishRemoved
  refreshHandler = async () => new Promise(resolve => { finishRemoved = resolve })
  const inFlight = page.refreshWatchlist()
  await new Promise(resolve => setImmediate(resolve))
  openMenu(stock(1).ts_code)
  assert.equal(page.data.watchMenu.first && page.data.watchMenu.last, true)
  act('delete')
  finishRemoved({ ts_code: stock(1).ts_code, warnings: [], change: '+9.00%' })
  await inFlight
  assert.equal(page.data.watchlistItems.length, 0, 'late quote cannot restore a deleted stock')
  assert.equal(watchlist.read().length, 0)
  assert.equal(page._watchlistSummaries.has(stock(1).ts_code), false)

  const app = { globalData: {} }
  global.getApp = () => app
  page.setData({ selected: stock(1), detail: stock(1), query: '测试股票' })
  page.onShow()
  assert.equal(page.data.selected.ts_code, stock(1).ts_code, 'native return preserves the existing detail; only explicit Home resets it')
  page.onUnload()
  console.log('local watchlist tests passed: cap, menu ordering/removal/detail sync, storage failure, first/manual/boundary/after-close refresh and late quotes')
}

run().catch(error => {
  console.error(error)
  process.exitCode = 1
})
