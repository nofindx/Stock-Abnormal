const assert = require('node:assert/strict')
const api = require('../../utils/api')
let messages = []
global.wx = { getStorageSync: () => [], setStorageSync() {}, showToast: value => messages.push(value.title) }
api.refreshWatchlistDetails = undefined
api.refreshStockDetail = async () => { throw Error('S1 unavailable') }
const { createStockPage } = require('./controller')
const stocks = [{ ts_code: '600000.SH', name: '隔离测试', symbol: '600000' }]
async function run() {
  for (const state of ['safe', 'triggered', 'regulated', 'suspended']) {
    const p = createStockPage(); p.data = { ...p.data }
    p.setData = values => Object.assign(p.data, values)
    p._watchlist = stocks; p.ensureStockCacheScope()
    const previous = { state, triggered: state === 'triggered', change: state === 'suspended' ? '—' : '+9.00%',
      badges: [{ key: state, state, label: state }], metrics: [] }
    p._watchlistSummaries.set(stocks[0].ts_code, previous)
    await p.refreshWatchlist()
    assert.equal(p._watchlistSummaries.get(stocks[0].ts_code), previous, 'S1 failure keeps the entire last confirmed object')
    const card = p.data.watchlistItems[0]
    assert.equal(card.state, state); assert.equal(card.triggered, previous.triggered)
    assert.deepEqual(card.badges, previous.badges); assert.equal(card.change, previous.change)
    assert.equal(p.data.watchlistRefreshing, false)
    assert.match(messages.at(-1), /刷新失败/)
  }
  console.log('watchlist S1 failure tests passed: safe/trigger/regulation/suspension retain complete coherent card with explicit error')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
