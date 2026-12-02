const assert = require('node:assert/strict')
const api = require('../../utils/api')
const watchlist = require('../../utils/watchlist')
const saved = new Map()
global.wx = { getStorageSync: key => saved.get(key), setStorageSync: (key, value) => saved.set(key, value), showToast() {} }
const stocks = Array.from({ length: 8 }, (_, i) => ({ ts_code: `${600000+i}.SH`, name: `股票${i}`, symbol: `${600000+i}` }))
const detail = code => ({ ts_code: code, name: code, warnings: [], change: '+1.00%' })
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
  finish.resolve({ items: p._watchlist.map(detail) })
  await s1Only
  console.log('batch watchlist tests passed: one8-stock request, two bridge updates, cache reuse, partial late results/removal and no single-stock token pollution')
}
run().catch(error => { console.error(error); process.exitCode=1 })
