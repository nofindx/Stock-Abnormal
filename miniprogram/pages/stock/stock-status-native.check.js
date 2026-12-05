// Actual Huasheng production read plus local rendering fixtures, no server writes.
const assert = require('node:assert/strict'), fs = require('node:fs'), auto = require('miniprogram-automator')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
async function run() {
  const app = await auto.connect({ wsEndpoint: process.env.WECHAT_AUTOMATION_URL || 'ws://127.0.0.1:9423' })
  const checks = [], shots = fs.mkdtempSync('/tmp/stock303-state-')
  try {
    await app.reLaunch('/pages/stock/index')
    await app.evaluate(() => { getCurrentPages().slice(-1)[0].openStockDetail({ ts_code: '600410.SH', name: '华胜天成', symbol: '600410' }); return true })
    let observed
    for (let n = 0; n < 150; n++) {
      observed = await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId);
        if (!p || !p.stockReadResult || p.data.detailLoading || r.data.secondaryBusy) return null
        return { label: p.data.detail.summaryStatus, records: p.data.detail.monitoringSummaries.length,
          axis: p.stockReadResult.stockState?.regulatoryState, name: p.data.detail.name,
          count: p.data.detail.warnings[1].currentText, detailError: p.data.detailError,
          rawMonitoring: p.stockReadResult.monitoringRecords }
      })
      if (observed) break
      await delay(100)
    }
    assert(observed, 'Huasheng did not load')
    assert.equal(observed.label, '无异动', 'ordinary count/reset records must not become regulatory monitoring')
    assert.equal(observed.records, 0)
    assert.deepEqual(observed.rawMonitoring, [])
    await app.screenshot({ path: shots + '/huasheng-safe.png' })
    checks.push({ case: 'Actual Huasheng read from current backend', ...observed })
    const fixtureCases = ['safe', 'risk', 'triggered', 'regulated', 'suspended', 'terminated', 'ipo', 'unknown', 'expired', 'wrong-stock']
    for (const name of fixtureCases) {
      const result = await app.evaluate(name => {
        const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId), raw = p.stockReadResult
        const base = { ...raw, monitoring: null, monitoringRecords: [], monitoringFacts: [],
          stockState: { ...raw.stockState, tradingState: 'normal', regulatoryState: 'ordinary-warning' },
          nextDayForecast: { ...raw.nextDayForecast, rules: [] } }
        const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10).replace(/-/g, '')
        const active = { riskTone: 'ordinary', active: true, monitorStartDate: today, monitorEndDate: today, ts_code: raw.ts_code }
        if (name === 'risk') base.nextDayForecast.rules = [{ ruleKey: 'severe_10d', direction: 'up', rule: '10日严重规则测试候选' }]
        if (name === 'triggered') base.warnings = raw.warnings.map((w, i) => i === 2 ? { ...w, upTriggered: true } : w)
        if (name === 'regulated') base.monitoringRecords = [active]
        if (name === 'suspended' || name === 'terminated') base.stockState.tradingState = name
        if (name === 'ipo') base.ruleApplicability = { applicable: false }
        if (name === 'unknown') base.dataQuality = { ...base.dataQuality, isComplete: false }
        if (name === 'expired') base.monitoringRecords = [{ ...active, monitorStartDate: '20200101', monitorEndDate: '20200102' }]
        if (name === 'wrong-stock') base.monitoringRecords = [{ ...active, ts_code: '000001.SZ' }]
        p.renderStockDetail(base, { items: [] }, p.data.selected, p.detailRequestId)
        return { case: name, label: p.data.detail.summaryStatus, tone: p.data.detail.summaryTone }
      }, name)
      assert.equal(result.label, ({ safe: '无异动', risk: '10 日偏离', triggered: '触发', regulated: '监管中', suspended: '停牌', terminated: '退市', ipo: '新股', unknown: '未知', expired: '无异动', 'wrong-stock': '无异动' })[name])
      checks.push(result)
    }
    await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId);
      p.renderStockDetail(p.stockReadResult, { items: [] }, p.data.selected, p.detailRequestId); return true })
    await app.reLaunch('/pages/stock/index')
    await app.evaluate(() => { getCurrentPages().slice(-1)[0].openBusinessPage('pages/monitor/index'); return true })
    let monitor
    for (let n = 0; n < 80; n++) {
      monitor = await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0], p = r._secondaryControllers.get(r.data.secondaryTopId);
        return p?.route === 'pages/monitor/index' ? { type: p.data.type, labels: p.data.types.map(t => t.label) } : null })
      if (monitor) break
      await delay(100)
    }
    assert.deepEqual(monitor, { type: 'severe', labels: ['严重异动', '一般异动', '退市整理'] })
    checks.push({ case: 'Monitor default/order; no suspension statistics', ...monitor })
    const report = { passed: true, release: require('../../release-info'), executedAtUtc: new Date().toISOString(),
      environment: 'WeChat Developer Tools', productionWrites: false, fixturesNotOfficialFacts: true, screenshotDirectory: shots, checks }
    if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify(report, null, 2) + '\n')
    console.log(JSON.stringify(report, null, 2))
  } finally { await app.reLaunch('/pages/stock/index'); await app.disconnect() }
}
run().catch(error => { if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify({ passed: false, error: String(error), executedAtUtc: new Date().toISOString() }, null, 2) + '\n'); console.error(error); process.exitCode = 1 })
