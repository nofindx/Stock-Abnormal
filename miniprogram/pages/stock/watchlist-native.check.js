// WeChat simulator integration: no production writes. Local watchlist is restored.
const assert = require('node:assert/strict')
const auto = require('miniprogram-automator')
const fs = require('node:fs')
const path = require('node:path')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
const fixtures = [
  { ts_code: '600825.SH', symbol: '600825', name: '新华传媒' },
  { ts_code: '301391.SZ', symbol: '301391', name: '卡莱特' },
  { ts_code: '002771.SZ', symbol: '002771', name: '真视通' }
]
async function run() {
  const app = await auto.connect({ wsEndpoint: process.env.WECHAT_AUTOMATION_URL || 'ws://127.0.0.1:9423' })
  const physical = async () => { await delay(180); app.pageMap.clear(); return app.currentPage() }
  const current = async () => {
    const root = await physical(), views = await root.data('secondaryViews') || []
    const top = views.at(-1)
    if (!top) return root
    const component = await root.$('#' + top.id)
    assert(component, 'active inline controller must be mounted: ' + top.kind)
    component.waitFor = async selector => {
      for (let n = 0; n < 80; n++) { if (await component.$(selector)) return; await delay(100) }
      throw Error('Element did not appear: ' + selector)
    }
    return component
  }
  const dispatch = (method, ...args) => app.evaluate((method, args) => {
    const root = getCurrentPages().slice(-1)[0]
    const active = root._secondaryControllers.get(root.data.secondaryTopId) || root
    active[method](...args); return true
  }, method, args)
  const exclusiveView = async () => {
    const root = await physical(), screens = await root.$$('.secondary-screen')
    let visible = 0
    for (const screen of screens) {
      const display = await screen.style('display'), size = await screen.size()
      if (display === 'none') { assert.equal(Number(size.width), 0); assert.equal(Number(size.height), 0) }
      else { visible++; assert(Number(size.width) > 0 && Number(size.height) > 0) }
    }
    assert.equal(visible, 1, 'only the current screen may render or receive touches')
    assert.equal((await app.evaluate(() => getCurrentPages().map(p => p.route))).length, 1, 'secondary entries must not invoke native slide routes')
    assert.equal(await (await root.$('page-container')).attribute('duration'), '0')
    assert.equal(await app.evaluate(() => getCurrentPages().slice(-1)[0].getTabBar().data.hide), false)
  }
  const stack = () => app.evaluate(() => { const p = getCurrentPages().slice(-1)[0]; return [p.route, ...(p._secondaryEntries || []).map(e => e.route)] })
  const view = () => app.evaluate(() => {
    const root = getCurrentPages().slice(-1)[0]
    const p = root._secondaryControllers.get(root.data.secondaryTopId) || root
    return { route: p.route, scope: p.data.scope, type: p.data.type, selected: p.data.selected,
      inputRows: p.data.inputRows, items: p.data.items, documentMode: p.data.documentMode,
      nativeDetail: p.data.nativeDetail, detailLoading: p.data.detailLoading, loading: p.data.loading,
      detailError: p.data.detailError, refreshing: p.data.refreshing }
  })
  const waitRoute = async route => {
    for (let attempt = 0; attempt < 80; attempt++) {
      await delay(100)
      if ((await stack()).at(-1) === route) { await delay(350); return }
    }
    throw Error('Did not reach ' + route + ': ' + JSON.stringify(await stack()))
  }
  const back = async () => {
    const before = await stack()
    const root = await physical(), container = await root.$('page-container')
    const header = await container.$('#secondary-header-' + await root.data('secondaryTopId'))
    await (await header.$('.page-header-back')).tap()
    await waitRoute(before.at(-2))
    assert.equal((await stack()).length, before.length - 1)
  }
  const openMenu = async index => {
    // The native root custom-tabbar remains visible on secondary screens.
    await app.evaluate(index => { const p = getCurrentPages().slice(-1)[0]; p.getTabBar().switchTab({ currentTarget: { dataset: { index } } }); return true }, index)
    await waitRoute(['pages/stock/index', 'pages/quotes/index', 'pages/my/index'][index])
  }
  const footerCheck = async (page, showEntries = false) => {
    if (!showEntries) {
      assert.equal(await page.$('.business-footer-link'), null)
      assert.equal(await page.$('.business-footer-separator'), null)
      assert.equal(await (await page.$('.business-footer-title')).text(), '源自异动助手')
      return
    }
    assert.deepEqual(await Promise.all((await page.$$('.business-footer-link')).map(e => e.text())), ['重点监控', '规则测算'])
    assert.deepEqual(await Promise.all((await page.$$('.business-footer-separator')).map(e => e.text())), ['·', '·'])
    const name = await page.$('.business-footer-title')
    for (const separator of await page.$$('.business-footer-separator')) {
      assert(Number.parseFloat(await separator.style('font-size')) > Number.parseFloat(await name.style('font-size')), 'footer separators are slightly larger than the text')
    }
    const parts = await page.$$('.business-footer-row > view')
    const rects = await Promise.all(parts.map(async e => ({ ...await e.offset(), ...await e.size() })))
    const centers = rects.map(rect => rect.top + Number(rect.height) / 2)
    assert(Math.max(...centers) - Math.min(...centers) <= 1)
    const row = await page.$('.business-footer-row'), rowOffset = await row.offset(), rowSize = await row.size()
    for (const rect of rects) assert(rect.left >= rowOffset.left - 1 && rect.left + Number(rect.width) <= rowOffset.left + Number(rowSize.width) + 1)
    for (const element of [name, ...await page.$$('.business-footer-link')]) {
      for (const property of ['font-size', 'font-weight', 'font-family', 'line-height', 'color']) assert.equal(await element.style(property), await name.style(property))
      assert.equal(await element.style('color'), 'rgb(75, 85, 99)')
    }
  }
  const settle = async () => {
    for (let attempt = 0; attempt < 80; attempt++) {
      const data = await view()
      if (!data.loading && !data.refreshing && !data.detailLoading) return
      await delay(200)
    }
    throw Error('Business read did not finish')
  }
  const geometry = []
  const cardGeometry = async (page, name, selector, infoSelector) => {
    const cards = await page.$$(selector)
    if (!cards.length) return
    const width = await app.evaluate(() => wx.getWindowInfo().windowWidth), scale = width / 750
    const first = { ...await cards[0].offset(), ...await cards[0].size() }
    const row = await page.$(infoSelector), rowSize = await row.size()
    assert(Math.abs(Number(first.height) - 120 * scale) < 1, name + ' card must be 120rpx')
    assert(Math.abs(Number(rowSize.height) - 48 * scale) < 1, name + ' information row must be 48rpx')
    let gap = null
    if (cards.length > 1) {
      const second = await cards[1].offset(); gap = second.top - first.top - Number(first.height)
      assert(Math.abs(gap - 10 * scale) < 1, name + ' card gap must be 10rpx')
    }
    geometry.push({ page: name, cardHeightRpx: Number(first.height) / scale, infoHeightRpx: Number(rowSize.height) / scale, gapRpx: gap === null ? null : gap / scale })
  }
  const shots = process.env.WECHAT_AUDIT_SHOTS_DIR || fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'stock301-native-'))
  fs.mkdirSync(shots, { recursive: true })
  const checks = [], record = value => { checks.push(value); console.log(value) }
  let saved, savedRead = false
  try {
    saved = await app.callWxMethod('getStorageSync', 'stockWatchlist'); savedRead = true
    fs.writeFileSync('/tmp/stock301-watchlist-native-backup.json', JSON.stringify(saved || []) + '\n')
    await app.callWxMethod('setStorageSync', 'stockWatchlist', [])
    await app.reLaunch('/pages/stock/index'); let page = await current()
    assert.deepEqual(await app.evaluate(() => getApp().globalData.releaseInfo), require('../../release-info'))
    await page.waitFor('.guide-card')
    assert.equal(await page.data('showAdPlaceholders'), false)
    assert.equal(Number((await (await page.$('.home-ad-frame')).size()).height), 0, 'disabled ad preview must not reserve space')
    assert.equal(await page.$('.home-ad-placeholder'), null)
    await page.setData({ showAdPlaceholders: true })
    assert(Number((await (await page.$('.home-ad-frame')).size()).height) > 0)
    assert.equal(await (await page.$('.home-ad-placeholder')).text(), '广告位')
    await page.setData({ showAdPlaceholders: false })
    assert.equal(await (await page.$('.guide-line-primary')).text(), '源自异动助手')
    assert.equal(await page.$('.threshold-table'), null, 'threshold rules have moved into the first Rules card')
    await footerCheck(page, true)
    await app.screenshot({ path: path.join(shots, 'native-home-secondary-links.png') })
    record('HOME: 原首页卡片保留；Logo/名称 · 重点监控 · 规则测算同一行、同字号/字重/灰色')
    await openMenu(2); page = await current()
    assert.deepEqual(await stack(), ['pages/my/index'])
    await dispatch('openDocument', 'rules'); await waitRoute('pages/rules/index'); page = await current()
    assert.deepEqual(await stack(), ['pages/my/index', 'pages/rules/index'], 'Rules is now a secondary view under My')
    await footerCheck(page, false)
    const headings = await Promise.all((await page.$$('.rules-heading')).map(e => e.text()))
    assert.equal(headings[0], '交易所最新异动规则')
    assert.equal(headings[1], '偏离值计算公式')
    assert(await page.$('.threshold-table'), 'Rules keeps the only threshold table')
    assert.equal((await page.$$('.formula-fraction')).length, 2)
    const formula = await page.$('.formula'), bounds = { ...await formula.offset(), ...await formula.size() }
    for (const element of await formula.$$('text')) {
      const rect = { ...await element.offset(), ...await element.size() }
      assert(rect.left >= bounds.left - 1 && rect.left + Number(rect.width) <= bounds.left + Number(bounds.width) + 1, 'one-line formula must fit its card')
    }
    assert.deepEqual(await Promise.all((await page.$$('.formula-numerator')).map(e => e.text())), ['证券期末收盘价', '对应指数期末点数'])
    assert.deepEqual(await Promise.all((await page.$$('.formula-denominator')).map(e => e.text())), ['证券期初前收盘价', '对应指数期初点数'])
    assert(headings.includes('偏离值计算公式') && headings.includes('计算口径'))
    await app.screenshot({ path: path.join(shots, 'native-rules-menu.png') })
    await back(); page = await current()
    assert.deepEqual(await stack(), ['pages/my/index'], 'My is a native root without a back arrow')
    await footerCheck(page, false)
    assert.equal(await (await page.$('.my-version')).text(), '版本 ' + require('../../release-info').miniProgramVersion)
    assert.equal(await page.$('.my-section-label'), null)
    assert.deepEqual(await Promise.all((await page.$$('.my-link image')).map(e => e.attribute('src'))), ['/assets/rules-info.svg', '/assets/user-agreement.svg', '/assets/privacy-shield.svg', '/assets/feedback.svg'])
    assert.equal(await (await page.$('.my-link[open-type="feedback"]')).attribute('open-type'), 'feedback')
    const cardSize = await (await page.$('.my-links')).size(), rowSize = await (await page.$('.my-link')).size()
    assert(Math.abs(Number(cardSize.width) - Number(rowSize.width)) <= 2)
    await app.screenshot({ path: path.join(shots, 'native-my-page.png') })
    const agreementViews = []
    for (const kind of ['privacy', 'user']) {
      if (kind === 'privacy') await dispatch('openDocument', 'privacy')
      else await dispatch('openDocument', 'user')
      await waitRoute('pages/privacy/index'); await exclusiveView(); page = await current()
      assert.deepEqual(await stack(), ['pages/my/index', 'pages/privacy/index'])
      assert.equal((await view()).documentMode, kind)
      await footerCheck(page)
      agreementViews.push({ headings: await Promise.all((await page.$$('.legal-heading')).map(e => e.text())), copy: await Promise.all((await page.$$('.legal-copy')).map(e => e.text())) })
      await back()
    }
    assert(!agreementViews[0].headings.some(text => agreementViews[1].headings.includes(text)))
    assert(!agreementViews[0].copy.some(text => agreementViews[1].copy.includes(text)))
    assert.equal(agreementViews[1].headings.at(-2), '广告说明')
    assert(agreementViews[1].copy.includes('本小程序涉及服务器租用，会持续产生费用。小程序可能展示微信官方广告；部分功能可由用户自主选择观看激励视频解锁。广告展示受平台服务状态和服务配置影响，页面设计会尽量考虑用户体验。'))
    await openMenu(0)
    record('MENU/MY: 首页/我的两个主页面，规则为我的首项二级入口；仅首页业务入口；同大四图标、双协议去重、版本/反馈正常；协议返回无叠层')
    await app.callWxMethod('setStorageSync', 'stockWatchlist', fixtures)
    await app.reLaunch('/pages/stock/index'); page = await current(); await page.waitFor('.watch-card')
    assert.equal(await page.data('watchlistLimit'), 8)
    await cardGeometry(page, 'watchlist', '.watch-card', '.watchlist-head')
    await (await page.$('.watch-card')).longpress(); await page.waitFor('.watch-menu-popover')
    const chosenCard = await page.$('.watch-card-selected'), actionBox = await page.$('.watch-menu-popover')
    const chosenRect = { ...await chosenCard.offset(), ...await chosenCard.size() }, actionRect = { ...await actionBox.offset(), ...await actionBox.size() }
    assert(Math.abs(chosenRect.top - actionRect.top) <= 1, 'actions share the card top')
    assert(Math.abs(Number(chosenRect.height) - Number(actionRect.height)) <= 1, 'actions share the card height')
    assert(Math.abs(chosenRect.left + Number(chosenRect.width) - actionRect.left - Number(actionRect.width)) <= 1, 'actions align to the card right edge')
    assert.equal((await page.$$('.watch-menu-action')).length, 3)
    await (await page.$('.watch-menu-action[data-action="delete"]')).tap(); await delay(200)
    assert.equal((await app.callWxMethod('getStorageSync', 'stockWatchlist')).length, 2)
    for (let n = 0; n < 80 && await page.data('watchlistRefreshing'); n++) await delay(150)
    await page.setData({ query: 'zst' })
    // The diagnostic ring holds at most 30 entries. Repeated runs can evict
    // prior context samples, so isolate this measurement before comparing counts.
    await app.evaluate(() => { getApp().globalData.requestPerformance = []; return true })
    const readsBeforePull = await app.evaluate(() => (getApp().globalData.requestPerformance || []).filter(item => item.path === '/api/v2/context').length)
    await page.callMethod('onPullDownRefresh')
    for (let n = 0; n < 100 && await page.data('watchlistRefreshing'); n++) await delay(150)
    assert.equal(await page.data('query'), 'zst')
    assert.equal(await page.data('watchlistRefreshing'), false)
    const readsAfterPull = await app.evaluate(() => (getApp().globalData.requestPerformance || []).filter(item => item.path === '/api/v2/context').length)
    assert(readsAfterPull > readsBeforePull, 'a retained search query cannot prevent the visible watchlist from acquiring fresh S1')
    await page.setData({ query: '' })
    record('WATCH/SEARCH: 保留检索词时下拉仍重读自选S1，结束刷新且保留文本')
    await (await page.$('.watch-card')).tap(); await waitRoute('pages/detail/index'); page = await current()
    assert.deepEqual(await stack(), ['pages/stock/index', 'pages/detail/index'])
    assert.equal(await page.$('.stock-navigation'), null)
    await footerCheck(page); await settle()
    await dispatch('editRow', { currentTarget: { dataset: { row: 0, field: 'stock' } }, detail: { value: '5' } })
    const inputs = (await view()).inputRows
    await dispatch('openDocument', 'privacy')
    await waitRoute('pages/privacy/index'); await back()
    assert.deepEqual((await view()).inputRows, inputs, 'document return preserves inputs')
    await back()
    assert.deepEqual(await stack(), ['pages/stock/index'])
    record('WATCH/DETAIL: 8只/触点管理保持；首页卡片进入详情，文档往返保留输入，返回恢复自选')
    for (const name of ['monitor', 'prediction']) {
      page = await current()
      await (await page.$(`.business-footer-link[data-page="pages/${name}/index"]`)).tap()
      await waitRoute(`pages/${name}/index`); page = await current(); await footerCheck(page); await settle()
      await cardGeometry(page, name, name === 'monitor' ? '.monitor-row' : '.prediction-row', name === 'monitor' ? '.snapshot-row' : '.prediction-snapshot-row')
      if (name === 'monitor') await dispatch('selectType', { currentTarget: { dataset: { type: 'severe' } } })
      const before = await view()
      if (before.items.length) await dispatch('openStock', { currentTarget: { dataset: { code: before.items[0].ts_code } } })
      else { record(name.toUpperCase() + ': empty list, no card to open'); await back(); continue }
      await waitRoute('pages/detail/index'); await settle(); await exclusiveView()
      await app.screenshot({ path: path.join(shots, 'settled-' + name + '-detail.png') })
      assert.deepEqual(await stack(), ['pages/stock/index', `pages/${name}/index`, 'pages/detail/index'])
      await back(); await exclusiveView(); const returned = await view()
      assert.equal(returned.type, before.type); assert.equal(returned.scope, before.scope)
      const identity = item => item.monitorKey || item.predictionKey || item.ts_code
      assert.deepEqual(returned.items.map(identity), before.items.map(identity))
      await back()
      record(`${name.toUpperCase()}: 二级列表→详情→实际来源，逐层返回保留筛选/列表、无叠层，再返回首页`)
    }
    for (const entry of ['new', 'legacy']) {
      // A cold-entry forwarder replaces the initial page before its reLaunch
      // callback returns; dispatch the real API without awaiting that old page.
      if (entry === 'new') await app.evaluate(() => { wx.reLaunch({ url: '/pages/detail/index?ts_code=600825.SH&from=stock_share' }); return true })
      else await app.evaluate(() => { wx.reLaunch({ url: '/pages/stock/index?ts_code=600825.SH&from=stock_share' }); return true })
      for (let attempt = 0; attempt < 100; attempt++) {
        await delay(150)
        if (JSON.stringify(await stack()) === JSON.stringify(['pages/stock/index', 'pages/detail/index'])) break
      }
      assert.deepEqual(await stack(), ['pages/stock/index', 'pages/detail/index'], entry + ' cold share has Back to Home')
      await delay(500); await settle()
      assert.equal((await view()).inputRows[0].stock, '')
    }
    await openMenu(2)
    assert.deepEqual(await stack(), ['pages/my/index'], 'explicit main menu closes secondary stack')
    await openMenu(0)
    record('SHARE/MENU: 冷分享补首页底栈并恢复默认输入；二级页主菜单切换清理原栈')
    const report = { date: new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10), timezone: 'Asia/Shanghai', executedAtUtc: new Date().toISOString(), screenshotDirectory: shots, environment: 'WeChat Developer Tools simulator', release: require('../../release-info'), checks, geometry,
      passed: true, productionWrites: false, notes: ['反馈仅核验原生入口，不代提交；真实发送由用户操作。'] }
    if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify(report, null, 2) + '\n')
    console.log(JSON.stringify(report, null, 2))
  } finally {
    if (savedRead) {
      if (saved) await app.callWxMethod('setStorageSync', 'stockWatchlist', saved)
      else await app.callWxMethod('removeStorageSync', 'stockWatchlist')
      await app.reLaunch('/pages/stock/index')
    }
    await app.disconnect()
  }
}
run().catch(error => {
  if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify({ passed: false, executedAtUtc: new Date().toISOString(), failure: 'Native watchlist/navigation check failed; see command output' }, null, 2) + '\n')
  console.error(error); process.exitCode = 1
})
