const assert = require('node:assert/strict')
const path = require('node:path')
// This diagnostic succeeds when the existing defects reproduce; it is not a passing product regression.
const root = process.argv[2] || process.cwd()
const from = x => require(path.join(root, x))
const api = from('miniprogram/utils/api')
const pdf = from('miniprogram/utils/open-pdf')
const watchlist = from('miniprogram/utils/watchlist')
const events = []
global.wx = { getStorageSync: () => [], setStorageSync() {}, showToast: value => events.push(value.title) }
global.getApp = () => ({ globalData: {} })
const results = []
async function main() {
  let complete
  api.getMonitor = () => new Promise(resolve => { complete = resolve })
  const opened = []
  pdf.openPdf = async url => opened.push(url)
  const { createMonitorPage } = from('miniprogram/pages/monitor/controller')
  const monitor = createMonitorPage()
  monitor.data = { ...monitor.data }
  monitor.setData = function(value) { Object.assign(this.data, value) }
  const fact = { monitorKey: 'same-notice', ts_code: '002148.SZ', sourceId: 'notice', riskTone: 'severe-10d', pdfAvailable: true, sourceUrl: '/api/monitor/announcement?old=1' }
  monitor.data.rawItems = [fact]
  monitor._monitorBusinessDate = from('miniprogram/utils/business-boundary').businessDateKey()
  monitor._monitorLoadedAt = Date.now() - 241000
  monitor._monitorHidden = false
  const opening = monitor.openSource({ currentTarget: { dataset: { url: fact.sourceUrl } } })
  monitor.onHide()
  complete({ items: [{ ...fact, sourceUrl: '/api/monitor/announcement?new=1' }] })
  await opening
  assert.equal(opened.length, 1, 'reproduction changed: an inactive controller no longer opens PDF')
  results.push({ id: 'AUDIT-304-01', reproduced: true, scenario: 'Leave monitor while its expired PDF authority is being renewed', expected: 'No PDF opens after logical navigation', actual: { monitorHidden: monitor._monitorHidden, openedAfterHide: opened.length } })
  monitor.onUnload()

  api.refreshWatchlistDetails = undefined
  api.refreshStockDetail = async () => { throw Error('isolated offline injection') }
  const { createStockPage } = from('miniprogram/pages/stock/controller')
  const p = createStockPage()
  p.data = { ...p.data }
  p.setData = function(value) { Object.assign(this.data, value) }
  const stock = { ts_code: '600000.SH', symbol: '600000', name: '隔离测试' }
  p._watchlist = [stock]
  p.ensureStockCacheScope()
  const previous = { state: 'triggered', badges: [{ key: 'triggered', state: 'triggered', label: '触发', tone: 'danger' }], triggered: true, change: '+9.00%', metrics: [] }
  p._watchlistSummaries.set(stock.ts_code, previous)
  await p.refreshWatchlist()
  const view = p.data.watchlistItems[0]
  assert.equal(view.state, 'unknown')
  assert.equal(view.triggered, false)
  assert.deepEqual(view.badges.map(x => x.label), ['触发'])
  results.push({ id: 'AUDIT-304-02', reproduced: true, scenario: 'A one-stock watchlist manual S1 request rejects before any new baseline', expected: 'Quote, badges and triggered border use one consistent fallback policy', actual: { state: view.state, displayedBadges: view.badges.map(x => x.label), redTriggeredBorder: view.triggered, change: view.change, toast: events.at(-1) }, scope: 'One-stock path is current; multi-stock uses same worker only on legacy backend fallback' })
  console.log(JSON.stringify({ observedAtUtc: new Date().toISOString(), runtimeChanged: false, productionWrites: false, results }, null, 2))
}
main().catch(error => { console.error(error); process.exitCode = 1 })
