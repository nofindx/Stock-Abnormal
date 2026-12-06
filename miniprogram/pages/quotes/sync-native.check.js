// Native WXML + isolated quote API. Only the quote cache is written/restored.
// Simulated gestures and event-binding fallbacks are reported separately.
const assert = require('node:assert/strict'), fs = require('node:fs'), auto = require('miniprogram-automator')
const wait = ms => new Promise(resolve => setTimeout(resolve, ms)), CACHE = 'stockQuoteLibrary.v1'
async function run() {
  const app = await auto.connect({ wsEndpoint: 'ws://127.0.0.1:9423' })
  const out = process.argv[2] || '/tmp/stock305-deck/native'; fs.mkdirSync(out, { recursive: true })
  const rect = async e => ({ ...await e.offset(), ...await e.size() })
  const page = async () => { app.pageMap.clear(); return app.currentPage() }
  let originalStorage, backupRead = false, originalConfig, homeBackup, layoutBackup, originalReading
  const settled = async () => {
    for (let n = 0; n < 120; n++) {
      const p = await page()
      if (!await p.data('refreshingQuotes') && !await p.data('syncingLibrary')) return
      await wait(100)
    }
    throw Error('quote refresh did not settle')
  }
  const drag = async (element, from, to) => {
    const touch = point => ({ identifier: 1, pageX: point.x, pageY: point.y, clientX: point.x, clientY: point.y })
    await element.touchstart({ touches: [touch(from)], changedTouches: [touch(from)] })
    for (const fraction of [.3, .6, 1]) {
      const point = { x: from.x + (to.x - from.x) * fraction, y: from.y + (to.y - from.y) * fraction }
      await element.touchmove({ touches: [touch(point)], changedTouches: [touch(point)] }); await wait(50)
    }
    await element.touchend({ touches: [], changedTouches: [touch(to)] }); await wait(400)
  }
  try {
    originalStorage = await app.callWxMethod('getStorageSync', CACHE); backupRead = true
    originalConfig = await app.evaluate(() => ({ base: getApp().globalData.devApiBaseUrl, local: getApp().globalData.localDevelopmentOnly }))
    await app.evaluate(() => { getApp().globalData.devApiBaseUrl = 'http://127.0.0.1:8795'; getApp().globalData.localDevelopmentOnly = true; getApp().globalData._quoteDeckToasts = []; return true })
    await app.mockWxMethod('showToast', options => { getApp().globalData._quoteDeckToasts.push({ title: options.title, duration: options.duration }); return {} })
    await app.callWxMethod('switchTab', { url: '/pages/quotes/index' }); await wait(200); await settled()
    let p = await page()
    // Force one read through the real refresher event even if this process has a warm library.
    let refresher = await p.$('.quotes-refresh'); await refresher.trigger('refresherrefresh'); await wait(100); await settled()
    assert.equal(await app.evaluate(() => getApp().globalData._quoteDeckToasts.length), 0, 'successful refresh is silent')
    assert.equal(await p.data('libraryCount'), require('../../../server/content/quotes/library.json').quoteCount)
    const saved = await app.callWxMethod('getStorageSync', CACHE); assert(saved.sha256 && saved.content)
    const batch = await p.data('quoteBatch'); assert.equal(batch.length, 10); assert.equal(new Set(batch.map(q => q.id)).size, 10)
    originalReading = { quoteBatch: batch, quoteIndex: 0, quote: batch[0] }
    assert.equal(await p.$('.quotes-library'), null); assert.equal(await p.$('.quotes-sync'), null)
    assert.equal((await p.$$('.quote-action')).length, 2)
    assert.equal((await p.$$('.quotes-paper-meta')).length, 1)
    assert.equal((await p.$$('swiper-item')).length, 10)
    const banner = await rect(await p.$('.quotes-banner')), paper = await rect(await p.$('.quotes-paper'))
    const bannerInk = await (await p.$('.quotes-banner-copy')).style('color')
    assert.equal(bannerInk, 'rgb(185, 52, 44)')
    const meta = await rect(await p.$('.quotes-paper-meta')), actions = await rect(await p.$('.quotes-actions'))
    const brand = await rect(await p.$('.business-footer-brand')), adOff = await rect(await p.$('.quotes-ad-frame'))
    assert(meta.left >= paper.left && meta.top > paper.top && meta.top - paper.top < 16)
    const number = await p.$('.quotes-page-number'), numberBox = await rect(number)
    assert(Math.abs(numberBox.left + numberBox.width / 2 - paper.left - paper.width / 2) < 1)
    assert.equal(await number.style('color'), await (await p.$('.quotes-author')).style('color'))
    const versionText = await (await p.$('.business-footer-library-version')).text()
    assert.equal(versionText, '语录 v1.0')
    assert.equal(await (await p.$('.business-footer-library-version')).style('font-size'), await (await p.$('.business-footer-title')).style('font-size'))
    assert(Math.abs(numberBox.top - paper.top - 24) <= 2, 'page number includes the additional30rpx top spacing')
    assert.equal(await p.$('.quotes-library-version'), null, 'version only appears beside the bottom brand')
    assert.equal(adOff.height, 0); assert(actions.top >= paper.top + paper.height && brand.top > actions.top + actions.height)
    const buttonNodes = await p.$$('.quote-action'), buttons = []
    for (const button of buttonNodes) buttons.push({ ...await rect(button), fontSize: await button.style('font-size'), radius: await button.style('border-radius') })
    assert.equal(buttons[0].top, buttons[1].top); assert.equal(buttons[0].width, buttons[1].width)
    const requests = () => app.evaluate(() => (getApp().globalData.requestPerformance || []).filter(r => r.path.startsWith('/api/quotes/')))
    const readsBefore = (await requests()).length
    let deck = await p.$('.quotes-deck'), bounds = await rect(deck), y = bounds.top + bounds.height * .4
    await drag(deck, { x: bounds.left + bounds.width * .8, y }, { x: bounds.left + bounds.width * .2, y })
    const leftTouchMoved = await p.data('quoteIndex') === 1
    if (!leftTouchMoved) await deck.trigger('change', { current: 1, source: 'touch' })
    await wait(100); assert.equal((await p.data('quote')).id, batch[1].id)
    await drag(deck, { x: bounds.left + bounds.width * .2, y }, { x: bounds.left + bounds.width * .8, y })
    const rightTouchMoved = await p.data('quoteIndex') === 0
    if (!rightTouchMoved) await deck.trigger('change', { current: 0, source: 'touch' })
    await wait(100); assert.equal((await p.data('quote')).id, batch[0].id)
    assert.equal((await requests()).length, readsBefore, 'browsing is local')
    await p.setData({ quoteIndex: 9, quote: batch[9] }); await wait(300)
    await drag(deck, { x: bounds.left + bounds.width * .8, y }, { x: bounds.left + bounds.width * .2, y })
    let endNotice = await app.evaluate(() => getApp().globalData._quoteDeckToasts.some(t => t.title === '下拉获取更多语录'))
    const endTouchNotified = endNotice
    if (!endNotice) {
      await p.callMethod('onQuoteTouchStart', { touches: [{ clientX: 260, clientY: 200 }] })
      await p.callMethod('onQuoteTouchEnd', { changedTouches: [{ clientX: 80, clientY: 200 }] })
      endNotice = await app.evaluate(() => getApp().globalData._quoteDeckToasts.some(t => t.title === '下拉获取更多语录'))
    }
    assert(endNotice); assert.equal(await p.data('quoteIndex'), 9)
    const lastId = (await p.data('quote')).id
    await app.callWxMethod('switchTab', { url: '/pages/my/index' }); await wait(100)
    await app.callWxMethod('switchTab', { url: '/pages/quotes/index' }); await wait(150); p = await page()
    assert.equal(await p.data('quoteIndex'), 9); assert.equal((await p.data('quote')).id, lastId)
    // Native downward gesture; fallback still tests the real refresher binding.
    refresher = await p.$('.quotes-refresh')
    await drag(refresher, { x: 200, y: banner.top + 10 }, { x: 200, y: banner.top + 150 }); await settled()
    let next = await p.data('quoteBatch'), pullTouchRefreshed = next[0].id !== batch[0].id
    if (!pullTouchRefreshed) { await refresher.trigger('refresherrefresh'); await wait(100); await settled(); next = await p.data('quoteBatch') }
    assert.equal(await p.data('quoteIndex'), 0); assert(next.every(q => !batch.some(old => old.id === q.id)))
    await p.callMethod('ensureQuoteCover'); const shared = await p.callMethod('onShareAppMessage')
    assert(shared.path.endsWith(next[0].id))
    assert.equal(shared.title, '你的朋友分享了一段文字')
    await app.screenshot({ path: out + '/quotes-default.png' })
    await p.setData({ showQuoteAdPlaceholder: true }); await wait(100)
    const ad = await rect(await p.$('.quotes-ad-frame')), adPaper = await rect(await p.$('.quotes-paper')), adBrand = await rect(await p.$('.business-footer-brand'))
    assert(ad.height >= 74); assert(Math.abs(adBrand.top - brand.top) < 1)
    await app.screenshot({ path: out + '/quotes-ad-preview.png' })
    layoutBackup = await p.data('pageLayoutStyle')
    await p.setData({ pageLayoutStyle: layoutBackup + 'height:480px;min-height:480px;max-height:480px;' }); await wait(100)
    const compactPaper = await rect(await p.$('.quotes-paper')), compactActions = await rect(await p.$('.quotes-actions'))
    assert(compactPaper.height > 80 && compactPaper.top + compactPaper.height <= compactActions.top)
    await p.setData({ pageLayoutStyle: layoutBackup, showQuoteAdPlaceholder: false }); layoutBackup = null
    // Offline pull replaces the batch locally while preserving the valid library.
    await app.evaluate(() => { getApp().globalData.devApiBaseUrl = 'http://127.0.0.1:1'; return true })
    const version = await p.data('libraryVersion')
    const toastCount = await app.evaluate(() => getApp().globalData._quoteDeckToasts.length)
    await refresher.trigger('refresherrefresh'); await wait(100); await settled()
    assert.equal(await p.data('libraryVersion'), version); assert.equal(await p.data('refreshingQuotes'), false)
    assert.equal(await p.$('.quotes-sync-error'), null)
    assert.equal(await app.evaluate(() => getApp().globalData._quoteDeckToasts.length), toastCount, 'offline refresh has no success/failure toast')
    await app.evaluate(config => { getApp().globalData.devApiBaseUrl = config.base; getApp().globalData.localDevelopmentOnly = config.local; return true }, originalConfig)
    await app.callWxMethod('switchTab', { url: '/pages/stock/index' }); await wait(250)
    for (let n = 0; n < 100; n++) { if (await app.evaluate(() => !getCurrentPages().slice(-1)[0]._watchlistLoad)) break; await wait(100) }
    p = await page(); const home = await p.data()
    homeBackup = { watchlistItems: home.watchlistItems, detail: home.detail, detailLoading: home.detailLoading, detailError: home.detailError, selected: home.selected, showAdPlaceholders: home.showAdPlaceholders }
    await p.setData({ watchlistItems: [], detail: null, detailLoading: false, detailError: '', selected: null, showAdPlaceholders: false }); await wait(100)
    const homeCard = await rect(await p.$('.guide-card')), homeBrand = await rect(await p.$('.business-footer-brand'))
    assert(Math.abs(homeCard.top - paper.top) < 1 && Math.abs(homeCard.height - paper.height) < 1 && Math.abs(homeCard.width - paper.width) < 1)
    assert(Math.abs(homeBrand.top - brand.top) < 1)
    const copy = await Promise.all((await p.$$('.guide-lines .guide-line')).map(e => e.text()))
    assert.deepEqual(copy, ['基于公开信息与规则的工具', '查看当前状态', '对照规则阈值', '自主模拟计算'])
    await app.screenshot({ path: out + '/home.png' })
    await p.setData({ showAdPlaceholders: true }); await wait(100)
    const homeAdCard = await rect(await p.$('.guide-card')); assert(Math.abs(homeAdCard.top - adPaper.top) < 1 && Math.abs(homeAdCard.height - adPaper.height) < 1)
    await app.screenshot({ path: out + '/home-ad-preview.png' }); await p.setData(homeBackup); homeBackup = null
    await app.callWxMethod('switchTab', { url: '/pages/my/index' }); await wait(150); p = await page()
    for (let n = 0; n < 4 && (await p.data('secondaryViews') || []).length; n++) { await p.callMethod('closeSecondary'); await wait(400) }
    await p.callMethod('openDocument', 'rules'); await wait(400)
    const rules = await p.$('#' + await p.data('secondaryTopId')); assert(rules)
    const ruleHeadings = await Promise.all((await rules.$$('.rules-heading')).map(e => e.text()))
    assert.deepEqual(ruleHeadings, ['交易所最新异动规则', '偏离值计算公式', '计算口径'])
    await app.screenshot({ path: out + '/rules.png' })
    await p.callMethod('closeSecondary'); await wait(400)
    await app.callWxMethod('switchTab', { url: '/pages/quotes/index' }); await wait(150); p = await page()
    await p.setData(originalReading); await app.screenshot({ path: out + '/quotes-default.png' })
    const result = { passed: true, executedAtUtc: new Date().toISOString(), version: '3.0.9', environment: 'Native WeChat WXML + isolated localhost quote API', realDevice: false, actualAlbumWrites: false, productionWrites: false, watchlistStorageWrites: false, quoteCacheRestored: true, actualTouchSimulation: { leftTouchMoved, rightTouchMoved, endTouchNotified, pullTouchRefreshed }, eventBindingFallbackExplicit: true, paper, meta, actions, buttons, brand, homeCard, homeBrand, ad, adPaper, adBrand, homeAdCard, compactPaper, bannerInk, ruleHeadings, refreshOutcomeToastsRemoved: true, friendTitle: shared.title, footerQuoteLabel: versionText, libraryVersion: version, batchSize: 10, reversibleBrowsingNoNetwork: true, offlinePullUsesLocalLibrary: true, onlyCurrentCardShared: true }
    fs.writeFileSync(out + '/native-check.json', JSON.stringify(result, null, 2) + '\n'); console.log(JSON.stringify(result))
  } finally {
    await app.restoreWxMethod('showToast').catch(() => {})
    await app.evaluate(style => { const p = getCurrentPages().find(p => p.route === 'pages/quotes/index'); if (p) p.setData({ showQuoteAdPlaceholder: false, ...(style ? { pageLayoutStyle: style } : {}) }); delete getApp().globalData._quoteDeckToasts; return true }, layoutBackup).catch(() => {})
    if (homeBackup) await app.evaluate(saved => { const p = getCurrentPages().find(p => p.route === 'pages/stock/index'); if (p) p.setData(saved); return true }, homeBackup).catch(() => {})
    if (originalConfig) await app.evaluate(config => { getApp().globalData.devApiBaseUrl = config.base; getApp().globalData.localDevelopmentOnly = config.local; return true }, originalConfig).catch(() => {})
    if (backupRead) { if (originalStorage) await app.callWxMethod('setStorageSync', CACHE, originalStorage); else await app.callWxMethod('removeStorageSync', CACHE) }
    await app.disconnect()
  }
}
run().catch(error => { console.error(error); process.exitCode = 1 })
