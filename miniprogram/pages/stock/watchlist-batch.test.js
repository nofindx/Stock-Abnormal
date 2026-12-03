const assert = require('node:assert/strict')
const api = require('../../utils/api')
const watchlist = require('../../utils/watchlist')
const saved = new Map()
global.wx = { getStorageSync: key => saved.get(key), setStorageSync: (key, value) => saved.set(key, value), showToast() {} }
const stocks = Array.from({ length: 8 }, (_, i) => ({ ts_code: `${600000+i}.SH`, name: `股票${i}`, symbol: `${600000+i}` }))
const detail = (code, deviation = '+1.00%') => ({ ts_code: code, name: code, change: '+1.00%',
  warnings: ['3 日偏离', '10 日同向', '10 日偏离', '30 日偏离'].map(title => title === '10 日同向'
    ? { title, up: '0', down: '0', exact_count: 0, availability: 'available', target: '阈值 4 次' }
    : { title, value: deviation, upValue: deviation, downValue: '0%', target: '阈值 +100% / -50%' }) })
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r }); return { promise, resolve } }
async function run() {
  let calls = [], finish, latestOptions, updates = 0
  api.getStockDetail = () => { throw Error('eight separate reads must not run') }
  api.refreshStockDetail = () => { throw Error('eight separate S2 jobs must not run') }
  api.refreshWatchlistDetails = (codes, options) => {
    calls.push(codes); latestOptions = options
    options.onS1({ items: codes.map(detail) })
    finish = deferred()
    return finish.promise
  }
  const make = require('./controller').createStockPage
  const p = { ...make(), setData(values) { updates++; Object.assign(this.data, values) } }
  p.data = { ...p.data }; p._watchlist = stocks.slice(); p._watchlistSummaries = new Map()
  saved.set('stockWatchlist', stocks)
  p.ensureStockCacheScope(); updates = 0
  const run = p.loadWatchlist()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls.length, 1)
  assert.equal(calls[0].length, 8)
  assert.equal(p.data.watchlistItems.length, 8)
  assert.equal(p.data.watchlistItems[7].change, '+1.00%', 'one S1 response renders all eight immediately')
  assert.equal(updates, 2, 'one bridge update for loading and one for the entire S1 list')
  assert.equal(p.refreshWatchlist(), run, 'rapid duplicate refresh shares one run')
  // Removing a member and publishing a newer detail while S2 is pending must win.
  p._watchlist = p._watchlist.slice(1)
  const second = p._watchlist[0].ts_code
  p._watchlistSummaries.set(second, { state: 'safe', change: '+9.00%', metrics: [] })
  finish.resolve({ items: stocks.map(item => ({ ...detail(item.ts_code), change: '+2.00%' })) })
  await run
  assert.equal(p.data.watchlistItems.length, 7)
  assert.equal(p.data.watchlistItems[0].change, '+9.00%')
  assert.equal(p.data.watchlistItems[1].change, '+2.00%')
  assert.equal(p.data.watchlistRefreshing, false)
  assert.equal(p._stockViews.size, 0, 'batch scope cannot become a single-stock authorized cached view')
  const count = calls.length
  await p.loadWatchlist()
  assert.equal(calls.length, count, 'same-session return stays local')
  const s1Only = p.loadWatchlist({ manual: true, realtime: false })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(latestOptions.realtime, false, 'boundary refresh may fetch only the new published S1')
  finish.resolve({ items: p._watchlist.map(stock => detail(stock.ts_code)) })
  await s1Only

  // Existing live cards must not visibly regress to an intermediate S1 close.
  const original = p.data.watchlistItems.map(item => ({ change: item.change, metrics: item.metrics }))
  const beforeManual = updates
  const manual = p.refreshWatchlist()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(updates, beforeManual + 1, 'only the spinner changes before S2, not the existing list')
  assert.deepEqual(p.data.watchlistItems.map(item => ({ change: item.change, metrics: item.metrics })), original)
  assert.equal(p.data.watchlistRefreshing, true)
  const newFacts = { ts_code: p._watchlist[0].ts_code, monitoringRecords: [{
    riskTone: 'ordinary', active: true, monitorStartDate: '20200101', monitorEndDate: '20991231'
  }] }
  finish.resolve({ items: p._watchlist.map(item => ({ ...detail(item.ts_code, '+6.00%'), ...(
    item.ts_code === newFacts.ts_code ? newFacts : {}), change: '+6.00%' })) })
  await manual
  assert(p.data.watchlistItems.every(item => item.change === '+6.00%'))
  assert.equal(p.data.watchlistItems[0].metrics[2].value, '+6.00%', 'latest deviation switches with the final quote')
  assert.equal(p.data.watchlistItems[0].state, 'regulated', 'new S1 regulatory facts arrive with the final current quote, never discarded')

  // S2 failure must eventually show the new S1 truth and an explicit failure,
  // rather than retain the prior regulatory facts forever.
  const failing = p.refreshWatchlist()
  await new Promise(resolve => setImmediate(resolve))
  assert(p.data.watchlistItems.every(item => item.change === '+6.00%'))
  finish.resolve({ items: p._watchlist.map(stock => detail(stock.ts_code)), refresh_state: 'failed', result_state: 'stale' })
  await failing
  assert.deepEqual(p.data.watchlistItems.map(item => item.change), p._watchlist.map(() => '+1.00%'))
  assert.equal(p.data.watchlistItems[0].metrics[2].value, '+1.00%', 'failed S2 uses the actual new baseline deviation, never an old/new mixture')
  assert.equal(p.data.watchlistItems[0].state, 'unknown', 'failed S2 is not described as a fresh safe card')
  assert.equal(p.data.watchlistRefreshing, false)

  // A newly added member has no earlier screen to keep; its S1 may appear
  // immediately, while all existing members stay unchanged until final S2.
  const newStock = { ts_code: '600099.SH', symbol: '600099', name: '新成员' }
  p._watchlist.push(newStock)
  const previousChange = p.data.watchlistItems[0].change
  const mixed = p.refreshWatchlist()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(p.data.watchlistItems.at(-1).ts_code, newStock.ts_code)
  assert.equal(p.data.watchlistItems.at(-1).change, '+1.00%')
  assert.equal(p.data.watchlistItems[0].change, previousChange)
  finish.resolve({ items: p._watchlist.map(item => ({ ...detail(item.ts_code), change: '+7.00%' })) })
  await mixed
  assert(p.data.watchlistItems.every(item => item.change === '+7.00%'))

  console.log('batch watchlist tests passed: one8-stock request, two bridge updates, cache reuse, no S1 flash, final facts/failure, new members, late removal and no single-stock token pollution')
}
run().catch(error => { console.error(error); process.exitCode=1 })
