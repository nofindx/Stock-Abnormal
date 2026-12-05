// Renderer fixtures only. Restore storage; never write production data.
const assert = require('node:assert/strict'), fs = require('node:fs'), auto = require('miniprogram-automator')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
async function run() {
  const app = await auto.connect({ wsEndpoint: 'ws://127.0.0.1:9423' })
  const checks = [], shots = fs.mkdtempSync('/tmp/stock303-overlap-')
  let saved
  try {
    saved = await app.callWxMethod('getStorageSync', 'stockWatchlist')
    await app.callWxMethod('setStorageSync', 'stockWatchlist', [{ ts_code: '600410.SH', name: '华胜天成', symbol: '600410' }])
    await app.reLaunch('/pages/stock/index')
    await (await app.currentPage()).callMethod('openStockDetail', { ts_code: '600410.SH', name: '华胜天成', symbol: '600410' })
    for (let n = 0; n < 150; n++) {
      if (await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId); return !!p?.stockReadResult && !p.data.detailLoading && !r.data.secondaryBusy })) break
      await delay(100)
    }
    // Wait for both first-open reads/quotes to settle before renderer fixtures.
    for (let n = 0; n < 100; n++) {
      if (await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0]; return !r.data.watchlistRefreshing && !r._watchlistLoad })) break
      await delay(100)
    }
    await delay(500)
    const cases = [
      ['safe', ['无异动']], ['ordinary-warning', ['无异动']], ['risk', ['30 日偏离']], ['trigger', ['触发']],
      ['regulation', ['监管中']], ['regulated-down', ['监管中']], ['regulated-both', ['监管中', '触发']], ['unregulated-down', ['无异动']], ['regulation-ordinary-warning', ['监管中', '3 日偏离']],
      ['regulation-ordinary-trigger', ['监管中', '触发']], ['overlap', ['监管中', '触发', '30 日偏离']],
      ['partial-trigger', ['触发']], ['ipo-regulation', ['新股', '监管中']],
      ['suspended-overlap', ['停牌', '监管中', '触发·停牌前', '10 日同向·停牌前']],
      ['delisting-regulation', ['退市整理', '监管中']],
      ['suspended-five', ['停牌', '退市整理', '监管中', '触发·停牌前', '10 日同向·停牌前']]
    ]
    for (const [name, expected] of cases) {
      const observed = await app.evaluate(name => {
        const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId), raw = p.stockReadResult
        if (!raw) throw Error('Detail failed to load')
        const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10).replace(/-/g, '')
        const active = { ts_code: raw.ts_code, riskTone: 'ordinary', monitorStartDate: today, monitorEndDate: today, active: true }
        const base = { ...raw, monitoring: null, monitoringRecords: [], monitoringFacts: [], ruleApplicability: { applicable: true },
          stockState: { ...raw.stockState, tradingState: 'normal' },
          dataQuality: { ...raw.dataQuality, isComplete: true, ruleFacts: { status: 'available' } },
          nextDayForecast: { ...raw.nextDayForecast, available: true, rules: [] },
          warnings: raw.warnings.map(w => ({ ...w, up: 0, down: 0, value: '0%', downValue: '0%', upValue: '0%', upTriggered: false, downTriggered: false, pendingEvents: [], availability: 'available', exact_count: 0 })) }
        const regulation = name.startsWith('regulation') || name.startsWith('regulated-') || ['overlap', 'suspended-overlap', 'ipo-regulation', 'delisting-regulation', 'suspended-five'].includes(name)
        if (regulation) base.monitoringRecords = [active]
        if (['regulated-down', 'regulated-both', 'unregulated-down'].includes(name)) base.warnings[2] = { ...base.warnings[2], downTriggered: true, downValue: '-51%' }
        if (name === 'regulated-both') base.warnings[2] = { ...base.warnings[2], upTriggered: true, upValue: '+101%', value: '+101%' }
        if (name.includes('ordinary-warning')) base.warnings[0] = { ...base.warnings[0], value: '+15%', upValue: '+15%' }
        if (name === 'regulation-ordinary-trigger') base.warnings[0].upTriggered = true
        if (['trigger', 'overlap', 'partial-trigger', 'suspended-overlap', 'suspended-five'].includes(name)) base.warnings[2].upTriggered = true
        if (['risk', 'overlap'].includes(name)) base.nextDayForecast.rules = [{ ruleKey: 'severe_30d', direction: 'up', rule: '30日上涨侧测算候选（测试夹具）' }]
      if (name === 'partial-trigger') { base.warnings[1].availability = 'unavailable'; base.warnings[1].exact_count = null }
        if (name === 'ipo-regulation') base.ruleApplicability.applicable = false
        if (['suspended-overlap', 'suspended-five'].includes(name)) {
          base.stockState.tradingState = 'suspended'
          base.stockState.suspension = { startDate: today, reason: '测试夹具：筹划重大事项' }
          base.warnings[1] = { ...base.warnings[1], up: 3, exact_count: 3 }
          base.nextDayForecast.rules = [{ ruleKey: 'same_direction_10d', direction: 'up', rule: '正式可用的停牌前同向候选（测试夹具）' }]
        }
        if (['delisting-regulation', 'suspended-five'].includes(name)) base.monitoringRecords.push({ ...active, riskTone: 'delisting-warning', monitorType: '退市整理期', delistingActive: true })
        r._watchlist = [{ ts_code: raw.ts_code, symbol: raw.symbol, name: raw.name }]
        p._watchlist = r._watchlist
        r.ensureStockCacheScope(); p.ensureStockCacheScope()
        p._overlapFixture = base
        p.renderStockDetail(base, { items: [] }, p.data.selected, p.detailRequestId)
        r.syncWatchlist()
        if (name === 'suspended-five') r._overlapFiveCard = r.data.watchlistItems[0]
        return { case: name, labels: p.data.detail.displayBadges.map(b => b.label), cardLabels: r.data.watchlistItems[0].badges.map(b => b.label),
          explanation: p.data.detail.explanation, price: p.data.detail.currentPrice, card: r.data.watchlistItems[0] }
      }, name)
      assert.deepEqual(observed.labels, expected, name + ' detail')
      const cardExpected = ['regulation-ordinary-warning', 'regulation-ordinary-trigger'].includes(name) ? ['监管中'] : expected
      assert.deepEqual(observed.cardLabels, cardExpected, name + ' watchlist (ordinary3d ignored)')
      if (name === 'regulated-down') { assert(!observed.explanation.calculation.some(line => line.includes('已触发'))); assert.equal(observed.card.triggered, false) }
      if (name === 'partial-trigger') assert(observed.explanation.data.some(line => line.includes('10 日同向')))
      if (['suspended-overlap', 'suspended-five'].includes(name)) { assert.equal(observed.price, '—'); assert.equal(observed.explanation.forecastTitle, '') }
      checks.push(observed)
    }
    await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId);
      const base = { ...p._overlapFixture, stockState: { ...p._overlapFixture.stockState, tradingState: 'normal' }, monitoringRecords: p._overlapFixture.monitoringRecords.slice(0, 1),
        warnings: p._overlapFixture.warnings.map((w, i) => i === 2 ? { ...w, value: '+101%', upValue: '+101%', upTriggered: true } : i === 1 ? { ...w, up: 0, exact_count: 0 } : w),
        nextDayForecast: { ...p._overlapFixture.nextDayForecast, rules: [{ ruleKey: 'severe_30d', direction: 'up', rule: '30日上涨侧测算候选（测试夹具）' }] } }
      p.renderStockDetail(base, { items: [] }, p.data.selected, p.detailRequestId); r.syncWatchlist(); return true })
    app.pageMap.clear()
    let root = await app.currentPage(), detail = await root.$('#' + await root.data('secondaryTopId'))
    assert.equal((await detail.$$('.status-pill')).length, 3)
    assert.equal(await detail.$('.next-day-forecast'), null, 'old mixed explanation removed')
    await app.screenshot({ path: shots + '/detail-overlap.png' })
    await app.evaluate(() => { getCurrentPages().slice(-1)[0].closeSecondary(); return true }); await delay(600)
    app.pageMap.clear(); root = await app.currentPage()
    const identity = await root.$('.watch-identity'), name = await identity.$('.watch-name'), code = await identity.$('.watch-code'), badges = await identity.$$('.watch-state')
    const codeRect = { ...await code.offset(), ...await code.size() }, nameRect = { ...await name.offset(), ...await name.size() }
    assert.equal(await name.text(), '华胜天成')
    const geometry = []
    for (const pill of badges) {
      const rect = { ...await pill.offset(), ...await pill.size() }
      assert(rect.top > codeRect.top || rect.left >= codeRect.left + Number(codeRect.width) - 1, 'badges follow code, never precede name')
      geometry.push(rect)
    }
    await app.screenshot({ path: shots + '/watchlist-overlap.png' })
    await root.setData({ watchlistItems: [checks.find(c => c.case === 'suspended-five').card] })
    await delay(200)
    const widest = await root.$$('.watch-state')
    if (widest.length !== 5) console.log(JSON.stringify({ five: checks.find(c => c.case === 'suspended-five').card, actual: await root.data('watchlistItems') }))
    assert.equal(widest.length, 5)
    const card = await root.$('.watch-card'), rect = { ...await card.offset(), ...await card.size() }
    const fullName = await root.$('.watch-name')
    assert.equal(await fullName.text(), '华胜天成')
    for (const pill of widest) { const offset = await pill.offset(), size = await pill.size();
      assert(offset.left >= rect.left && offset.left + Number(size.width) <= rect.left + Number(rect.width) + 1, 'five badges remain within the card') }
    await app.screenshot({ path: shots + '/watchlist-five-badges.png' })
    await card.longpress()
    const panel = await root.$('.watch-menu-popover'), menu = { ...await panel.offset(), ...await panel.size() }
    assert(Math.abs(Number(menu.height) - Number(rect.height)) < 1, 'menu retains full adaptive card height')
    const report = { passed: true, release: require('../../release-info'), executedAtUtc: new Date().toISOString(),
      environment: 'WeChat Developer Tools simulator', realDevice: false, productionWrites: false,
      fixturesNotProductionFacts: true, screenshotDirectory: shots, card: rect, name: nameRect, code: codeRect, badges: geometry, checks }
    if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify(report, null, 2) + '\n')
    console.log(JSON.stringify({ passed: true, cases: checks.length, screenshotDirectory: shots, cardHeight: rect.height }, null, 2))
  } finally {
    await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r?._secondaryControllers?.get(r.data.secondaryTopId);
      r?._watchlistSummaries?.clear(); r?._stockViews?.clear(); p?._watchlistSummaries?.clear(); p?._stockViews?.clear(); return true })
    if (saved !== undefined) await app.callWxMethod('setStorageSync', 'stockWatchlist', saved || [])
    await app.reLaunch('/pages/stock/index'); await app.disconnect()
  }
}
run().catch(error => { console.error(error); process.exitCode = 1 })
