const assert = require('node:assert/strict')
const api = require('../../utils/api')
const { createStockPage } = require('./controller')
let id = 0, hidden = 0, reads = 0
const timers = new Map(), nativeSetTimeout = setTimeout, nativeClearTimeout = clearTimeout
const app = { globalData: {} }
global.getApp = () => app
global.getCurrentPages = () => []
global.setTimeout = (fn, delay) => { const key = ++id; timers.set(key, { fn, delay }); return key }
global.clearTimeout = key => timers.delete(key)
global.wx = { hideKeyboard() { hidden++ }, navigateTo(options) { app.opened = options.url; options.success() }, showToast() {} }
const tick = () => new Promise(resolve => setImmediate(resolve))
let resolveSearch, rejectSearch
api.searchStocks = () => { reads++; return new Promise((resolve, reject) => { resolveSearch = resolve; rejectSearch = reject }) }
function page() { const def = createStockPage(); return { ...def, data: JSON.parse(JSON.stringify(def.data)), setData(values) { Object.assign(this.data, values) } } }
function fireTimer() { const [key, timer] = [...timers][0]; timers.delete(key); timer.fn() }
async function run() {
 const p = page(), stock = { ts_code: '002771.SZ', symbol: '002771', name: '真视通' }
 p.onQueryInput({ detail: { value: 'zst' } })
 assert.equal(timers.size, 1)
 p.dismissSearch()
 assert.equal(timers.size, 0); assert.equal(p.data.query, 'zst'); assert.equal(reads, 0)
 p.onSearchFocus(); fireTimer(); assert.equal(reads, 1)
 // Native input blur can precede an outside tap. In-flight responses must still
 // be invalidated even when focus is false and no suggestions have arrived yet.
 p.onSearchBlur(); p.dismissSearch(); resolveSearch({ items: [stock], total: 1 }); await tick()
 assert.deepEqual(p.data.suggestions, [])
 p.onSearchFocus(); fireTimer(); rejectSearch(Error('late error')); p.dismissSearch(); await tick()
 assert.equal(p.data.searchError, '')
 p.onSearchFocus(); fireTimer(); resolveSearch({ items: [stock], total: 1, hasMore: false }); await tick()
 assert.equal(p.data.suggestions[0].ts_code, stock.ts_code)
 const before = [...p.data.suggestions]; p.onSearchBlur(); p.keepSearchOpen()
 assert.deepEqual(p.data.suggestions, before, 'blur from tapping a suggestion cannot remove the row before its tap')
 await p.openStockDetail({ currentTarget: { dataset: { index: 0 } } })
 assert(app.opened.includes('ts_code=002771.SZ')); assert.deepEqual(p.data.suggestions, [])
 assert.equal(p.data.query, '', 'selecting a suggestion clears the stock search')
 const h = hidden, rows = [{ stock: '5', index: '1' }]
 p.data.selected = stock; p.data.detail = { ts_code: stock.ts_code }; p.data.inputRows = rows
 p.dismissSearch()
 assert.equal(hidden, h, 'normal simulation taps must not dismiss their keyboard')
 assert.equal(p.data.selected, stock); assert.equal(p.data.inputRows, rows)
 p.onSearchFocus(); assert.equal(timers.size, 0, 'refocus selected stock cannot clear detail or simulation')
 p.data.query = '新华'; p.onHide(); assert.deepEqual(p.data.suggestions, [])
 assert.equal(p.data.query, '', 'hiding a page clears the stock search')
 // Empty native input must never receive an asynchronous handler return.
 const editing = page(); let listReads = 0
 editing.loadWatchlist = () => { listReads++; return Promise.resolve() }
 for (const text of ['xin', '新', '新华', '新华传媒', '新华', '新', '']) {
  const returned = editing.onQueryInput({detail:{value:text,cursor:text.length}})
  assert.equal(editing.data.query, text)
  assert.equal(returned, text ? undefined : '', 'bindinput cannot return a Promise to the native input')
 }
 assert.equal(listReads, 1); assert.equal(timers.size, 0)
 const beforeInvalid = editing.searchRequestId
 for (const payload of [undefined, {}, {detail:{}}, {detail:{value:undefined}}, {detail:{value:null}}]) editing.onQueryInput(payload)
 assert.equal(editing.data.query, ''); assert.equal(editing.searchRequestId, beforeInvalid)
 // A completed Chinese commit still searches after cancelling/deleting pinyin.
 const queries = []; api.searchStocks = q => { queries.push(q); return Promise.resolve({items:[stock],total:1}) }
 const chinese = page(); chinese.loadWatchlist = editing.loadWatchlist
 chinese.onQueryInput({detail:{value:'zhen'}}); chinese.onQueryInput({detail:{value:''}})
 chinese.onQueryInput({detail:{value:'真视通'}}); fireTimer(); await tick()
 assert.deepEqual(queries, ['真视通']); assert.equal(chinese.data.suggestions[0].name, '真视通')
 chinese.onQueryInput({detail:{value:''}})
 assert.equal(chinese.data.query, ''); assert.deepEqual(chinese.data.suggestions, [])
 const markup = require('node:fs').readFileSync(require('node:path').join(__dirname, 'index.wxml'), 'utf8')
 assert(markup.includes('focus="{{searchFocused}}"'), 'native focus must track dismissal so refocus can start another search')
 assert(markup.includes('bindtap="onSearchFocus"'), 'tapping an already focused input can reopen a dismissed search')
 console.log('search input tests passed: Chinese/pinyin/delete/retype, synchronous native return, absent composition values, dismissal/races/selection and simulation keyboard')

}
run().catch(error => { console.error(error); process.exitCode = 1 }).finally(() => { global.setTimeout = nativeSetTimeout; global.clearTimeout = nativeClearTimeout })
