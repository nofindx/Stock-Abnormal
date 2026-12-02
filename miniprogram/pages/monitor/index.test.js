const assert = require('assert')
const fs = require('fs')
const path = require('path')
const template = fs.readFileSync(path.join(__dirname, 'index.wxml'), 'utf8')
assert(template.includes('item.pdfAvailable && item.sourceUrl'))
assert(!template.includes('item.pdfCached && item.sourceUrl'))

let pageDefinition
global.Page = (definition) => { pageDefinition = definition }
const requests = []
const apiPath = require.resolve('../../utils/api')
require.cache[apiPath] = {
  id: apiPath,
  filename: apiPath,
  loaded: true,
  exports: {
    getMonitor: (options) => new Promise((resolve, reject) => requests.push({ options, resolve, reject }))
  }
}
const { isVisibleMonitorItem } = require('./index')
assert.strictEqual(pageDefinition.data.type, 'severe')
assert.deepStrictEqual(pageDefinition.data.types.map(item => item.label), ['严重异动', '风险提示', '退市整理'])

assert.strictEqual(isVisibleMonitorItem({ riskTone: 'ordinary', symbol: '920229', name: '世纪数码' }), true)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'ordinary', symbol: '002731', name: '*ST萃华' }), false)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'severe-10d', symbol: '510300', name: 'ETF' }), false)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'ordinary', symbol: '100001', name: '测试证券' }), false)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'severe-30d', symbol: '920575', name: 'ST康乐' }), false)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'severe-30d', symbol: '600000', name: '某某退' }), false)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'delisting-warning', symbol: '301139', name: '*ST元道' }), true)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'severe-10d', symbol: '920229', name: '世纪数码', eventDirection: 'down', marketChange: -5.48 }), false)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'severe-10d', symbol: '688137', name: '近岸蛋白', eventDirection: 'up', marketChange: -7.79 }), true)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'severe-10d', symbol: '301190', name: '善水科技', eventDirection: 'up', marketChange: -3.35 }), true)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'severe-10d', symbol: '600825', name: '新华传媒', eventDirection: 'up', marketChange: 10.01 }), true)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'severe-10d', symbol: '688137', name: '近岸蛋白', marketChange: -7.79 }), true)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'ordinary', symbol: '301234', name: '五洲医疗', marketChange: 1.25 }), true)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'ordinary', symbol: '301234', name: '五洲医疗', marketChange: -11.27 }), true)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'ordinary', symbol: '301234', name: '五洲医疗' }), true)
assert.strictEqual(isVisibleMonitorItem({ riskTone: 'delisting-warning', symbol: '301139', name: '*ST元道', marketChange: -10 }), true)

async function testTabSwitchUsesOneSnapshotAndDropsSupersededResponse() {
  const page = Object.assign({}, pageDefinition, {
    data: JSON.parse(JSON.stringify(pageDefinition.data)),
    setData(patch, callback) {
      this.data = { ...this.data, ...patch }
      if (callback) callback()
    }
  })

  page.onLoad()
  assert.strictEqual(requests.length, 1)
  assert.strictEqual(requests[0].options.type, 'all')

  page.selectType({ currentTarget: { dataset: { type: 'risk' } } })
  assert.strictEqual(requests.length, 1, 'tab switch joins the original all-list request')
  assert.deepStrictEqual(page.data.items, [])
  const newer = page.loadData()
  assert.strictEqual(requests.length, 2)
  assert.strictEqual(requests[1].options.type, 'all')

  requests[0].resolve({ items: [{ ts_code: '301313.SZ', symbol: '301313', days: 7 }], updatedAt: '2026-11-04 16:00' })
  await Promise.resolve()
  assert.deepStrictEqual(page.data.items, [], 'late response for the previous tab cannot restore stale items')

  requests[1].resolve({ items: [{ ts_code: '301313.SZ', symbol: '301313', riskTone: 'ordinary', days: 1 },
    { ts_code: '002724.SZ', symbol: '002724', riskTone: 'severe-10d', days: 2 },
    { ts_code: '301139.SZ', symbol: '301139', name: '*ST元道', riskTone: 'delisting-warning', days: 3 }], updatedAt: '2026-11-05 09:00' })
  await newer
  assert.strictEqual(page.data.items[0].days, '01')
  page.selectType({ currentTarget: { dataset: { type: 'all' } } })
  assert.strictEqual(page.data.type, 'risk', 'removed all tab cannot select an invisible filter')
  assert.strictEqual(page.data.items.length, 1)
  page.selectType({ currentTarget: { dataset: { type: 'severe' } } })
  assert.strictEqual(page.data.items[0].symbol, '002724')
  page.selectType({ currentTarget: { dataset: { type: 'delisting' } } })
  assert.strictEqual(page.data.items[0].symbol, '301139', 'delisting tab keeps its existing unfiltered records')
  page.selectType({ currentTarget: { dataset: { type: 'risk' } } })
  assert.strictEqual(page.data.items[0].days, '01', 'tabs share the newest countdown, never old per-tab copies')
  page.selectType({ currentTarget: { dataset: { type: 'rules' } } })
  assert.strictEqual(page.data.type, 'risk', 'removed rules tab cannot change the selected filter')
  assert.strictEqual(page.data.items[0].days, '01')
  assert.strictEqual(requests.length, 2, 'invalid tab selection must not read another snapshot')
  page.onUnload()
}

testTabSwitchUsesOneSnapshotAndDropsSupersededResponse().then(() => {
  console.log('monitor tab-switch freshness tests passed')
}).catch((error) => {
  console.error(error)
  process.exitCode = 1
})

console.log('monitor display-filter tests passed')
