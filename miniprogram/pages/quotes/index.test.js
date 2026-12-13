const assert = require('node:assert/strict')
const images = require('../../utils/quote-image'), share = require('../../utils/stock-share')
const { client: adsClient } = require('../../utils/ads-config')
const lib = require('../../utils/quote-library')
const { catalogue, initialQuote } = lib
const originalQuoteById = lib.quoteById
let resolvedExtra = null
lib.quoteById = id => resolvedExtra && id === resolvedExtra.id ? resolvedExtra : originalQuoteById(id)
let syncCalls = [], syncHandler = async () => ({ status: 'current', library: catalogue() })
lib.syncLibrary = options => { syncCalls.push(options); return syncHandler(options) }
lib.shouldSyncLibrary = () => true
let definition, menu = {}, app = { globalData: {} }, renders = [], saves = [], toasts = [], deferredSave, failSave = false
let quoteAdSlot = null, quoteAdCalls = 0
adsClient.placement = async key => { quoteAdCalls++; assert.equal(key, 'quotes_top'); return quoteAdSlot }
images.renderQuoteImage = async (page, quote, cover) => {
  renders.push({ id: quote.id, cover })
  if (!cover && deferredSave) return new Promise(resolve => { deferredSave.resolve = resolve })
  return { path: '/tmp/' + quote.id + (cover ? '-cover' : '-save') + '.png' }
}
share.saveStockShareImage = async path => { saves.push(path); if (failSave) throw Error('未获保存授权，图片未保存') }
global.Page = value => { definition = value }
global.getCurrentPages = () => []
global.getApp = () => app
global.wx = { getWindowInfo: () => ({ statusBarHeight: 24 }), showToast: value => toasts.push(value) }
require('./index')
function page(options = {}) {
  const p = { ...definition, route: 'pages/quotes/index', data: { ...definition.data }, getTabBar: () => ({ setData: value => Object.assign(menu, value) }), setData(values) { Object.assign(this.data, values) } }
  p.onLoad(options); p.onShow(); return p
}
const change = (p, current) => p.onQuoteChange({ detail: { current } })
const leftAtEdge = p => {
  p.onQuoteTouchStart({ touches: [{ clientX: 260, clientY: 200 }] })
  p.onQuoteTouchEnd({ changedTouches: [{ clientX: 80, clientY: 210 }] })
}
async function run() {
  const p = page(); await p._syncLibraryTask; await p.ensureQuoteCover()
  await p._quoteAdPolicyTask
  assert.equal(menu.selected, 1)
  assert.equal(p.data.libraryCount, 20); assert.equal(p.data.libraryVersion, catalogue().version)
  assert.equal(p.data.showQuoteLibraryCount, true)
  assert.equal(p.data.hideToolDisclaimer, true)
  assert.equal(p.data.quoteBatch.length, 10); assert.equal(p.data.quoteIndex, 0)
  assert.equal(p.data.quote.id, initialQuote().id)
  assert.equal(new Set(p.data.quoteBatch.map(q => q.id)).size, 10)
  assert.equal(p.data.quoteAdsEnabled, false); assert.equal(p.data.showQuoteAdPlaceholder, false)
  p.onQuoteAdVisibility({ detail: { visible: true } }); assert.equal(p.data.quoteAdVisible, false)
  quoteAdSlot = { unitId: 'adunit-quoteTest' }
  await p.refreshQuoteAdPolicy()
  assert.equal(p.data.quoteAdsEnabled, true, 'quotes top ad is enabled only by its server placement config')
  p.onQuoteAdVisibility({ detail: { visible: true } }); assert.equal(p.data.quoteAdVisible, true)
  p.onQuoteAdVisibility({ detail: { visible: false } }); assert.equal(p.data.quoteAdVisible, false)
  quoteAdSlot = null
  await p.refreshQuoteAdPolicy()
  assert.equal(p.data.quoteAdsEnabled, false, 'missing/disabled server placement hides the quote ad')
  adsClient.placement = async () => { throw Error('configuration unavailable') }
  await p.refreshQuoteAdPolicy()
  assert.equal(p.data.quoteAdsEnabled, false, 'configuration failure keeps the quote ad hidden')
  const callsBeforeLateConfig = quoteAdCalls
  let finishAdPolicy
  adsClient.placement = () => new Promise(resolve => { finishAdPolicy = resolve })
  const hiddenAdPage = page(); await Promise.resolve(); hiddenAdPage.onHide(); finishAdPolicy({ unitId: 'adunit-old' }); await hiddenAdPage._quoteAdPolicyTask
  assert.equal(hiddenAdPage.data.quoteAdsEnabled, false, 'late ad config cannot enable a hidden page')
  adsClient.placement = async () => null
  assert(quoteAdCalls >= callsBeforeLateConfig)
  const first = p.data.quote, originalBatch = p.data.quoteBatch
  const beforeSwipe = syncCalls.length
  change(p, 1); assert.equal(p.data.quote.id, originalBatch[1].id)
  change(p, 0); assert.equal(p.data.quote.id, first.id, 'right swipe restores the exact previous sentence')
  change(p, -1); change(p, 10); assert.equal(p.data.quoteIndex, 0)
  assert.equal(syncCalls.length, beforeSwipe, 'swipes never make network requests')
  leftAtEdge(p); assert.equal(toasts.length, 0, 'normal swipe never shows the end notice')
  change(p, 9); leftAtEdge(p)
  assert.equal(toasts.at(-1).title, '下拉获取更多语录'); assert.equal(p.data.quoteBatch, originalBatch)
  const endCount = toasts.length; leftAtEdge(p); assert.equal(toasts.length, endCount, 'end notice is throttled')
  p.onQuoteTouchStart({ touches: [{ clientX: 100, clientY: 200 }] })
  p.onQuoteTouchEnd({ changedTouches: [{ clientX: 105, clientY: 330 }] })
  assert.equal(toasts.length, endCount, 'downward refresh gesture is not mistaken for horizontal end swipe')
  p.onHide(); p.onShow(); await p._syncLibraryTask
  assert.equal(p.data.quoteIndex, 9); assert.equal(p.data.quoteBatch, originalBatch, 'tab return retains the batch and position')
  syncHandler = async () => ({ status: 'updated', library: { version: '1.1.0', total: 1263 } })
  const refreshToastCount = toasts.length
  await p.refreshQuotes()
  assert.equal(syncCalls.at(-1).force, true); assert.equal(p.data.libraryVersion, '1.1.0')
  assert.equal(p.data.libraryCount, 1263)
  assert.equal(p.data.quoteIndex, 0); assert.equal(p.data.refreshingQuotes, false)
  assert(p.data.quoteBatch.every(q => !originalBatch.some(old => old.id === q.id)))
  assert.equal(toasts.length, refreshToastCount, 'successful pull completes without a toast')
  const onlineBatch = p.data.quoteBatch
  syncHandler = async () => { throw Error('offline') }
  await p.refreshQuotes()
  assert.equal(toasts.length, refreshToastCount, 'failed sync still changes the local batch without a toast')
  assert.equal(p.data.libraryVersion, '1.1.0'); assert.equal(p.data.refreshingQuotes, false)
  assert.equal(p.data.libraryCount, 1263, 'failed refresh retains the verified count')
  assert(p.data.quoteBatch.every(q => !onlineBatch.some(old => old.id === q.id)))
  const toastCount = toasts.length, automaticFailure = page(); await automaticFailure._syncLibraryTask
  assert.equal(toasts.length, toastCount, 'automatic check failure is silent')
  syncHandler = async () => ({ status: 'current', library: catalogue() })
  await p.ensureQuoteCover(); const sharedQuote = p.data.quote
  let metadata = p.onShareAppMessage()
  assert.equal(metadata.title, '')
  assert(metadata.path.endsWith(sharedQuote.id)); assert.match(metadata.imageUrl, /-cover.png$/)
  const loadedQuote = p.data.quote; p.data.quote = null
  assert.equal(p.onShareAppMessage().title, ''); p.data.quote = loadedQuote
  assert(!JSON.stringify(metadata).includes('source'))
  await p.saveQuoteImage(); assert(saves.at(-1).includes(sharedQuote.id)); assert.match(saves.at(-1), /-save.png$/)
  assert.equal(toasts.at(-1).title, '已保存到相册')
  failSave = true; await p.saveQuoteImage(); assert.match(toasts.at(-1).title, /未获保存授权/); failSave = false
  deferredSave = {}; const saving = p.saveQuoteImage(), beforeSave = saves.length
  change(p, 1); deferredSave.resolve({ path: '/tmp/late.png' }); await saving; deferredSave = null
  assert.equal(saves.length, beforeSave, 'swiping while an export completes cancels the old album write')
  await p.ensureQuoteCover(); assert(p.onShareAppMessage().path.endsWith(p.data.quoteBatch[1].id), 'share always uses the visible card')
  assert.equal(page({ quote_id: first.id }).data.quote.id, first.id)
  assert.equal(page({ quote_id: '../bad' }).data.quote.id, initialQuote().id)
  const warm = catalogue().authors[1].quotes[0]
  app.globalData.pendingQuoteId = warm.id; p.onShow(); await p._syncLibraryTask
  assert.equal(p.data.quote.id, warm.id); assert.equal(p.data.quoteIndex, 0); assert.equal(app.globalData.pendingQuoteId, '')
  let finishSync
  syncHandler = () => new Promise(resolve => { finishSync = resolve })
  const missing = { id: 'ffffffffffffffff', text: '完整库中的分享句子。', author: '测试人物' }
  const receiver = page({ quote_id: missing.id }); resolvedExtra = missing
  finishSync({ status: 'updated', library: { version: '1.1.0', total: 1263 } }); await receiver._syncLibraryTask
  assert.equal(receiver.data.quote.id, missing.id); assert.equal(receiver.data.quoteBatch[0].id, missing.id)
  resolvedExtra = null
  const canceled = page({ quote_id: missing.id }); change(canceled, 1); const reading = canceled.data.quote
  resolvedExtra = missing; finishSync({ status: 'updated', library: { version: '1.1.0', total: 1263 } }); await canceled._syncLibraryTask
  assert.equal(canceled.data.quote.id, reading.id); resolvedExtra = null
  // A hidden old pull must not replace reading or release a new pull's spinner.
  syncHandler = async () => ({ status: 'current', library: catalogue() })
  const race = page(); await race._syncLibraryTask
  const finishes = []; syncHandler = () => new Promise(resolve => finishes.push(resolve))
  const old = race.refreshQuotes(); assert.equal(race.refreshQuotes(), old); await Promise.resolve()
  race.onHide(); race._quotesVisible = true
  const newer = race.refreshQuotes(); await Promise.resolve(); const stable = race.data.quoteBatch
  finishes[0]({ status: 'current', library: catalogue() }); await old
  assert.equal(race.data.quoteBatch, stable); assert.equal(race.data.refreshingQuotes, true)
  finishes[1]({ status: 'current', library: catalogue() }); await newer
  assert.notEqual(race.data.quoteBatch, stable); assert.equal(race.data.refreshingQuotes, false)
  const late = race.refreshQuotes(); await Promise.resolve(); const last = race.data.quoteBatch
  race.onUnload(); finishes[2]({ status: 'current', library: catalogue() }); await late
  assert.equal(race.data.quoteBatch, last, 'unloaded refresh never replaces the deck')
  p.onResize(); assert.match(p.data.pageLayoutStyle, /68px/)
  p.onUnload()
  console.log('quotes page tests passed:10 unique cards, reversible local swipes/end notice, pull sync/fallback/single-flight, retained tabs, shared-card/album correctness and stale-intent cancellation')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
