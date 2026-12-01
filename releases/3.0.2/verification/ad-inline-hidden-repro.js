// Isolated controller/component replay. No server, real ad unit or production writes.
// Diagnostic exit success means completed; inspect `reproduced` for the defect.
const assert = require('node:assert/strict')
const path = require('node:path')
const root = path.resolve(__dirname, '../../..')
const { client } = require(path.join(root, 'miniprogram/utils/ads-config'))
const api = require(path.join(root, 'miniprogram/utils/api'))
const { inlinePage } = require(path.join(root, 'miniprogram/utils/inline-page-component'))
const { createPredictionPage } = require(path.join(root, 'miniprogram/pages/prediction/controller'))
const tick = async () => { for (let n = 0; n < 40; n++) await Promise.resolve() }
let completeStatus, created = 0, modals = 0
const originalPolicy = client.policy
client.policy = async () => ({ mode: 'rewarded', ready: true, unitId: 'adunit-localtest' })
api.getPredictions = async () => ({ items: [], nextDayAvailable: true, targetTradeDate: '20990104' })
api.getNextPredictionStatus = () => new Promise(resolve => { completeStatus = resolve })
global.getApp = () => ({ globalData: {} })
global.wx = {
  showToast() {}, getAppBaseInfo: () => ({ SDKVersion: '3.17.3' }),
  showModal(options) { modals++; options.success({ confirm: true }) },
  createRewardedVideoAd() {
    created++
    return { onClose() {}, offClose() {}, onError() {}, offError() {}, destroy() {}, show: () => Promise.resolve() }
  }
}
const definition = inlinePage(createPredictionPage, 'pages/prediction/index')
const page = {
  ...definition.methods,
  properties: { entryId: 'local-ad-review', entryOptions: {}, active: true },
  data: { ...definition.data, active: true },
  setData(values) { Object.assign(this.data, values) }
}
async function run() {
  definition.lifetimes.attached.call(page)
  try {
    await page.initialLoad
    const pending = page.switchScope({ currentTarget: { dataset: { scope: 'next_day' } } })
    await tick()
    assert.equal(typeof completeStatus, 'function')
    // Match the inline active observer when another detail covers prediction.
    page.properties.active = false
    page.data.active = false
    definition.observers.active.call(page, false)
    assert.equal(page._secondaryShown, false)
    completeStatus({ available: true, targetTradeDate: '20990105' })
    await tick()
    const result = {
      case: 'prediction covered by detail while next-readiness response is pending',
      productionReads: false, productionWrites: false, realAdRequest: false,
      active: page.properties.active,
      expectedModals: 0, actualModals: modals,
      expectedVideoCreations: 0, actualVideoCreations: created,
      reproduced: created > 0
    }
    definition.lifetimes.detached.call(page)
    await pending
    process.stdout.write(JSON.stringify(result, null, 2) + '\n')
  } finally {
    if (page._secondaryMounted) definition.lifetimes.detached.call(page)
    client.policy = originalPolicy
  }
}
run().catch(error => { console.error(error); process.exitCode = 1 })
