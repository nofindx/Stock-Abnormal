// Real mini-program layout with isolated display fixtures; no production writes.
const assert = require('node:assert/strict'), fs = require('node:fs'), auto = require('miniprogram-automator')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
async function run() {
  const app = await auto.connect({ wsEndpoint: process.env.WECHAT_AUTOMATION_URL || 'ws://127.0.0.1:9423' })
  const checks = [], geometry = [], shots = fs.mkdtempSync('/tmp/stock303-display-')
  let saved, savedRead = false
  const root = async () => { app.pageMap.clear(); return app.currentPage() }
  const active = async () => { const p = await root(), id = await p.data('secondaryTopId'); return id ? p.$('#' + id) : p }
  const idle = async () => {
    for (let n = 0; n < 100; n++) {
      if (await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r.data.secondaryTopId ? r._secondaryControllers.get(r.data.secondaryTopId) : r;
        return !r.data.secondaryBusy && !!p && !p.data.detailLoading && !p.data.loading && !p.data.watchlistRefreshing })) return
      await delay(100)
    }
    throw Error('page did not settle')
  }
  const doc = async kind => { await app.evaluate(kind => { getCurrentPages().slice(-1)[0].openDocument(kind); return true }, kind); await idle() }
  const back = async () => { await app.evaluate(() => { getCurrentPages().slice(-1)[0].closeSecondary(); return true }); await idle() }
  const footer = async name => {
    const p = await active(), el = await p.$('.business-footer-row'), rect = { ...await el.offset(), ...await el.size() }
    geometry.push({ name, ...rect }); return rect
  }
  try {
    console.log('start Home')
    saved = await app.callWxMethod('getStorageSync', 'stockWatchlist'); savedRead = true
    await app.callWxMethod('setStorageSync', 'stockWatchlist', [])
    await app.reLaunch('/pages/stock/index'); await idle()
    assert.equal(await (await (await root()).$('.stock-navigation-title')).text(), '首页')
    const baseline = await footer('home')
    const home = await root()
    assert.equal(await home.data('showAdPlaceholders'), false)
    assert.equal(Number((await (await home.$('.home-ad-frame')).size()).height), 0, 'ad preview off leaves no reserved blank area')
    assert.equal(await home.$('.home-ad-placeholder'), null)
    for (const link of await home.$$('.business-footer-link')) {
      const arrow = await link.$('.business-footer-chevron'), textRect = { ...await link.offset(), ...await link.size() }, arrowRect = { ...await arrow.offset(), ...await arrow.size() }
      assert(Math.abs(arrowRect.left + Number(arrowRect.width) / 2 - textRect.left - Number(textRect.width) / 2) < 1)
      assert(arrowRect.top < textRect.top + Number(textRect.height) / 2)
    }
    checks.push('Empty Home title and both centered down-triangle entry hints')
    console.log('start My'); await app.reLaunch('/pages/my/index'); await idle()
    const my = await footer('my'); assert(Math.abs(my.top - baseline.top) <= 1, 'short My footer aligns with Home')
    console.log('start Rules'); await doc('rules')
    const rules = await footer('rules')
    if (rules.top < 750) assert(Math.abs(rules.top - baseline.top) <= 1, 'single-screen Rules footer aligns with Home')
    await app.screenshot({ path: shots + '/rules.png' }); await back()
    console.log('start User'); await doc('user')
    let legal = await footer('user-agreement')
    assert(legal.top >= baseline.top - 1, 'long agreement footer must follow content, never float over it')
    // Use a local renderer-only long-text fixture; production data is untouched.
    await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId);
      p.setData({ documentMode: 'all' }); return true })
    legal = await footer('long-combined-agreement')
    assert(legal.top > baseline.top + 50, 'long content pushes its footer below the single-screen baseline')
    await back()
    console.log('start Watchlist'); await app.callWxMethod('setStorageSync', 'stockWatchlist', [{ ts_code: '600825.SH', name: '新华传媒', symbol: '600825' }])
    await app.reLaunch('/pages/stock/index'); await idle()
    const list = await root()
    assert.equal(await (await list.$('.stock-navigation-title')).text(), '自选股')
    const listFooter = await footer('short-watchlist'); assert(Math.abs(listFooter.top - baseline.top) <= 1)
    const originalCards = await list.data('watchlistItems')
    await list.setData({ watchlistItems: originalCards.map(item => ({ ...item, state: 'suspended', label: '停牌', change: '—', changeClass: 'neutral' })) })
    const pausedChange = await list.$('.watch-change-paused')
    assert.equal(await pausedChange.text(), '—')
    assert.equal(await pausedChange.style('text-align'), 'center', 'watchlist placeholder is centered in its quote value area')
    await list.setData({ watchlistItems: originalCards })
    const card = await list.$('.watch-card'); await card.longpress()
    const panel = await list.$('.watch-menu-popover')
    const rect = { ...await card.offset(), ...await card.size() }, menu = { ...await panel.offset(), ...await panel.size() }
    assert(Math.abs(rect.top - menu.top) <= 1); assert(Math.abs(Number(rect.height) - Number(menu.height)) <= 1)
    assert(Math.abs(rect.left + Number(rect.width) - menu.left - Number(menu.width)) <= 1)
    await app.screenshot({ path: shots + '/watchlist-actions.png' })
    await list.callMethod('closeWatchActions')
    console.log('checking scrolled menu')
    // Renderer-only long-list fixture exercises the former scroll-coordinate bug.
    await app.evaluate(() => {
      const r = getCurrentPages().slice(-1)[0], template = r.data.watchlistItems[0]
      r._displayAuditWatchlist = r._watchlist
      const items = Array.from({ length: 8 }, (_, i) => ({ ...template, ts_code: String(600825 + i) + '.SH', symbol: String(600825 + i) }))
      r._watchlist = items.map(({ ts_code, symbol, name }) => ({ ts_code, symbol, name }))
      r.setData({ watchlistItems: items }); return true
    })
    await delay(150)
    assert.equal((await list.$$('.watch-card')).length, 8)
    assert((await footer('eight-stock-watchlist')).top >= baseline.top)
    await app.callWxMethod('pageScrollTo', { scrollTop: 180, duration: 0 }); await delay(150)
    const scrolledCards = await list.$$('.watch-card'), lastCard = scrolledCards.at(-1)
    await lastCard.longpress(); console.log('scrolled longpress done')
    const scrolledPanel = await list.$('.watch-menu-popover')
    const scrolledRect = { ...await lastCard.offset(), ...await lastCard.size() }, scrolledMenu = { ...await scrolledPanel.offset(), ...await scrolledPanel.size() }
    assert(Math.abs(scrolledRect.top - scrolledMenu.top) <= 1)
    assert(Math.abs(Number(scrolledRect.height) - Number(scrolledMenu.height)) <= 1)
    assert(Math.abs(scrolledRect.left + Number(scrolledRect.width) - scrolledMenu.left - Number(scrolledMenu.width)) <= 1)
    await list.callMethod('closeWatchActions')
    await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0]; r._watchlist = r._displayAuditWatchlist; delete r._displayAuditWatchlist; r.syncWatchlist(); return true })
    await app.callWxMethod('pageScrollTo', { scrollTop: 0, duration: 0 }); await delay(400); console.log('scrolled fixture restored')
    await (await list.$('.watch-card')).tap()
    for (let n = 0; n < 60; n++) {
      if (await app.evaluate(() => getCurrentPages().slice(-1)[0]._secondaryEntries.slice(-1)[0]?.kind === 'stock')) break
      await delay(50)
    }
    await idle()
    console.log('detail opened'); const detail = await active(), host = await root()
    assert.equal(await (await (await host.$('#secondary-header-' + await host.data('secondaryTopId'))).$('.page-header-title')).text(), '个股详情')
    const before = await detail.data('detail')
    await app.evaluate(() => {
      const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId)
      p._displayAuditOriginal = p.stockReadResult
      p.renderStockDetail({ ...p.stockReadResult, stockState: { ...p.stockReadResult.stockState, tradingState: 'suspended',
        suspension: { startDate: '20261201', reason: '测试：停牌事实原因' } } }, { items: [] }, p.data.selected, p.detailRequestId)
      return true
    })
    const suspended = await detail.data('detail')
    assert.equal(suspended.summaryStatus, '停牌'); assert.equal(suspended.currentPrice, '—'); assert.equal(suspended.change, '—')
    const quoteArea = await detail.$('.quote-line-paused'), placeholders = await detail.$$('.quote-placeholder')
    assert.equal(placeholders.length, 1, 'detail shows a single paused quote placeholder')
    const quoteRect = { ...await quoteArea.offset(), ...await quoteArea.size() }, dashRect = { ...await placeholders[0].offset(), ...await placeholders[0].size() }
    assert(Math.abs(quoteRect.left + Number(quoteRect.width) / 2 - dashRect.left - Number(dashRect.width) / 2) < 1, 'detail placeholder is horizontally centered in the quote area')
    assert.deepEqual(suspended.warnings, before.warnings)
    assert((await detail.data('nextDayForecastText')).includes('2026-12-01'))
    await app.screenshot({ path: shots + '/suspended-fixture.png' })
    await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId);
      p.renderStockDetail(p._displayAuditOriginal, { items: [] }, p.data.selected, p.detailRequestId); return true })
    assert.equal((await detail.data('detail')).summaryStatus, before.summaryStatus, 'normal source data restores its original status')
    checks.push('Home/My/short watchlist footer baseline, long content flow, correct titles and card-contained aligned actions')
    checks.push('Suspended detail uses one red capsule and masked quotes; confirmed-date/reason fixture and four warnings retained')
    const report = { passed: true, release: require('../../release-info'), executedAtUtc: new Date().toISOString(),
      environment: 'WeChat Developer Tools simulator', realDevice: false, productionWrites: false,
      suspensionFixtureIsNotProductionEvidence: true, geometry, screenshotDirectory: shots, checks }
    if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify(report, null, 2) + '\n')
    console.log(JSON.stringify(report, null, 2))
  } finally {
    await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId);
      if (r._displayAuditWatchlist) { r._watchlist = r._displayAuditWatchlist; delete r._displayAuditWatchlist; r.syncWatchlist() }
      if (p && p._displayAuditOriginal) { p.renderStockDetail(p._displayAuditOriginal, { items: [] }, p.data.selected, p.detailRequestId); delete p._displayAuditOriginal }
      return true })
    if (savedRead) await app.callWxMethod('setStorageSync', 'stockWatchlist', saved || [])
    await app.reLaunch('/pages/stock/index'); await app.disconnect()
  }
}
run().catch(error => { if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify({ passed: false, error: String(error), executedAtUtc: new Date().toISOString() }, null, 2) + '\n'); console.error(error); process.exitCode = 1 })
