const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const api = require('../utils/api')
const { client } = require('../utils/ads-config')
const { inlinePage } = require('../utils/inline-page-component')
const { createPredictionPage } = require('./prediction/controller')
const { createStockPage } = require('./stock/controller')
const tick = async () => { for (let n = 0; n < 40; n++) await Promise.resolve() }
const policy = () => ({ mode: 'rewarded', ready: true, unitId: 'adunit-inlineTest' })
const target = '20990105'
const app = { globalData: {} }
let ads = [], modals = 0
global.getApp = () => app
global.wx = {
  getStorageSync: () => [], setStorageSync() {}, removeStorageSync() {},
  showToast() {}, getAppBaseInfo: () => ({ SDKVersion: '3.17.3' }),
  showModal(options) { modals++; options.success({ confirm: true }) },
  createRewardedVideoAd() {
    const ad = { onClose(fn) { this.close = fn }, offClose() {}, onError() {}, offError() {},
      show: () => Promise.resolve(), load: () => Promise.resolve(), destroy() {} }
    ads.push(ad)
    return ad
  }
}
api.getPredictions = async () => ({ items: [], nextDayAvailable: true, targetTradeDate: target })
api.getNextPredictionStatus = async () => ({ available: true, targetTradeDate: target })

function mount(factory, route) {
  const definition = inlinePage(factory, route)
  const page = { ...definition.methods,
    properties: { entryId: 'ad-test', entryOptions: {}, active: true },
    data: { ...JSON.parse(JSON.stringify(definition.data)), active: true },
    setData(values) { Object.assign(this.data, values) } }
  definition.lifetimes.attached.call(page)
  return {
    page,
    active(value) {
      page.properties.active = value
      page.data.active = value
      definition.observers.active.call(page, value)
    },
    dispose() { definition.lifetimes.detached.call(page) }
  }
}
function stockDetail() {
  return { ts_code: '000001.SZ', symbol: '000001', name: '测试', tradeDate: '20261112',
    currentPrice: '10', change: '+1.00%', simulationApplicability: { applicable: true },
    futureTradeDates: ['20261113', '20261116'],
    simulationBase: { stock: [1, 2], index: [0, 0], dates: ['20261111', '20261112'] },
    stockState: { marketDataState: 'complete' }, dataQuality: { ruleFacts: { status: 'complete' }, isComplete: true },
    warnings: [], monitoringFacts: [], nextDayForecast: { available: true, targetTradeDate: '20261113', rules: [] } }
}
async function run() {
  const markup = fs.readFileSync(path.join(__dirname, 'stock/index.wxml'), 'utf8')
  const homeAd = markup.match(/<official-ad placement="home_history_below"[^>]+>/)[0]
  assert(homeAd.includes('!nativeDetail'), 'Home placement must never qualify inside inline stock detail')

  client.policy = async () => policy()
  for (const returnBeforeResponse of [false, true]) {
    let finishReadiness
    api.getNextPredictionStatus = () => new Promise(resolve => { finishReadiness = resolve })
    const view = mount(createPredictionPage, 'pages/prediction/index')
    try {
      await view.page.initialLoad
      const startAds = ads.length, startModals = modals
      const pending = view.page.switchScope({ currentTarget: { dataset: { scope: 'next_day' } } })
      await tick()
      assert.equal(typeof finishReadiness, 'function')
      view.active(false)
      if (returnBeforeResponse) view.active(true)
      finishReadiness({ available: true, targetTradeDate: target })
      await tick()
      const unwantedAd = ads[startAds]
      if (unwantedAd) { view.dispose(); await pending }
      assert.equal(ads.length, startAds, 'leaving the inline view invalidates a pending launch even after returning')
      assert.equal(modals, startModals, 'hidden/stale intent must not open a consent modal')
      await pending
      assert.equal(view.page.data.scope, 'today')
      assert.equal(view.page.data.nextUnlocking, false)
    } finally { if (view.page._secondaryMounted) view.dispose() }
  }

  client.policy = async () => policy()
  const stock = mount(() => createStockPage({ nativeDetail: true }), 'pages/detail/index')
  try {
    await tick()
    stock.page.detailRequestId = 1
    stock.page.renderStockDetail(stockDetail(), { items: [] }, { ts_code: '000001.SZ' }, 1)
    let finishPolicy
    client.policy = () => new Promise(resolve => { finishPolicy = resolve })
    const startAds = ads.length, startModals = modals
    const pending = stock.page.expandSimulation()
    await tick()
    stock.active(false)
    stock.active(true)
    finishPolicy(policy())
    await tick()
    const unwantedAd = ads[startAds]
    if (unwantedAd) { stock.dispose(); await pending }
    assert.equal(ads.length, startAds, 'simulation cannot start from a prior inline activation')
    assert.equal(modals, startModals)
    await pending
    assert.equal(stock.page.data.visibleDays, 2)
  } finally { if (stock.page._secondaryMounted) stock.dispose() }

  client.policy = async () => policy()
  const completedStock = mount(() => createStockPage({ nativeDetail: true }), 'pages/detail/index')
  try {
    await tick()
    completedStock.page.detailRequestId = 1
    completedStock.page.renderStockDetail(stockDetail(), { items: [] }, { ts_code: '000001.SZ' }, 1)
    completedStock.page.data.inputRows[0].stock = '3'
    const startAds = ads.length
    const pending = completedStock.page.expandSimulation()
    await tick()
    completedStock.active(true) // Repeated parent setData is not a new visit.
    completedStock.page._secondaryHide()
    ads[startAds].close({ isEnded: true })
    await pending
    completedStock.page._secondaryShow()
    assert.equal(completedStock.page.data.visibleDays, 10)
    assert.equal(completedStock.page.data.inputRows[0].stock, '3')
    completedStock.active(false)
    completedStock.active(true)
    await completedStock.page.expandSimulation()
    assert.equal(ads.length, startAds + 1, 'completed simulation remains expanded after inline return')
  } finally { completedStock.dispose() }

  client.policy = async () => policy()
  api.getNextPredictionStatus = async () => ({ available: true, targetTradeDate: target })
  const prediction = mount(createPredictionPage, 'pages/prediction/index')
  try {
    await prediction.page.initialLoad
    const startAds = ads.length
    const pending = prediction.page.switchScope({ currentTarget: { dataset: { scope: 'next_day' } } })
    await tick()
    assert.equal(ads.length, startAds + 1)
    // A physical hide caused by a native video does not change logical active.
    prediction.page._secondaryHide()
    ads[startAds].close({ isEnded: true })
    await pending
    assert.equal(prediction.page.data.nextUnlocked, true, 'native video hide must not lose a completed grant')
    prediction.page._secondaryShow()
    await prediction.page.switchScope({ currentTarget: { dataset: { scope: 'today' } } })
    prediction.active(false)
    prediction.active(true)
    await prediction.page.switchScope({ currentTarget: { dataset: { scope: 'next_day' } } })
    assert.equal(ads.length, startAds + 1, 'returning to an earned grant does not replay a video')
    assert.equal(prediction.page.data.scope, 'next_day')
  } finally { prediction.dispose() }
  console.log('inline ad navigation tests passed: Home-only placement, hidden/returned pending launch, simulation, native video hide and retained grants')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
