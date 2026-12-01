const assert = require('node:assert/strict')
const { createLaunchAd, validConfig } = require('./launch-ad')
const tick = async () => { for (let i = 0; i < 15; i++) await Promise.resolve() }
const config = enabled => ({ enabled, type: 'interstitial', unitId: enabled ? 'adunit-launchTest' : '', allowedVersions: ['3.0.2'] })
function setup(options = {}) {
  const ads = [], calls = []
  const controller = createLaunchAd({ version: '3.0.2',
    fetchConfig: options.fetchConfig || (async () => { calls.push('config'); return config(options.enabled !== false) }),
    platform: () => ({ getAppBaseInfo: () => ({ SDKVersion: options.sdk || '3.17.3' }),
      createInterstitialAd: options.unsupported ? undefined : () => {
        const ad = { onClose(fn) { this.close = fn }, onError(fn) { this.error = fn }, offClose() {}, offError() {},
          destroy() { calls.push('destroy') }, show() { calls.push('show'); return options.showError ? Promise.reject({ errCode: options.showError }) : Promise.resolve() } }
        ads.push(ad); return ad
      } }) })
  return { controller, ads, calls }
}
async function run() {
  assert.equal(validConfig(config(false), '3.0.2'), true)
  assert.equal(validConfig(config(true), '3.0.1'), false)
  assert.equal(validConfig({ ...config(true), unitId: '' }, '3.0.2'), false)
  const disabled = setup({ enabled: false })
  assert.equal(await disabled.controller.tryShow(), 'disabled')
  assert.equal(disabled.ads.length, 0)
  const active = setup(), pending = active.controller.tryShow()
  await tick()
  assert.equal(active.controller.state().showing, true)
  assert.equal(await active.controller.tryShow(), 'already-attempted')
  active.controller.background()
  assert.equal(active.controller.state().showing, true, 'native ad background does not auto-close it')
  assert.deepEqual(active.calls, ['config', 'show'], 'no load/retry/destroy before the user closes')
  active.ads[0].close()
  assert.equal(await pending, 'closed')
  assert.equal(active.calls.filter(c => c === 'destroy').length, 1)
  active.ads[0].close()
  assert.equal(active.calls.filter(c => c === 'destroy').length, 1)
  for (const err of [2001, 2002, 2003, 1004]) {
    const failed = setup({ showError: err })
    assert.equal(await failed.controller.tryShow(), 'unavailable')
    assert.equal(failed.calls.filter(c => c === 'show').length, 1)
    assert.equal(await failed.controller.tryShow(), 'already-attempted', 'frequency/no-fill errors cannot show later')
  }
  const offline = setup({ fetchConfig: async () => { throw Error('offline') } })
  assert.equal(await offline.controller.tryShow(), 'unavailable')
  for (const options of [{ unsupported: true }, { sdk: '2.5.0' }]) {
    const old = setup(options)
    assert.equal(await old.controller.tryShow(), 'unsupported')
    assert.equal(old.ads.length, 0)
  }
  for (const cause of ['navigation', 'background', 'dispose']) {
    let complete, current = true
    const delayed = setup({ fetchConfig: () => new Promise(resolve => { complete = resolve }) })
    const result = delayed.controller.tryShow(() => current)
    if (cause === 'navigation') current = false
    if (cause === 'background') delayed.controller.background()
    if (cause === 'dispose') delayed.controller.dispose()
    complete(config(true))
    assert.equal(await result, 'cancelled')
    assert.equal(delayed.ads.length, 0, cause + ' cancels a late startup ad')
  }
  const thrown = setup()
  assert.equal(await thrown.controller.tryShow(() => { throw Error('page closed') }), 'unavailable')
  assert.equal(thrown.ads.length, 0)
  console.log('launch ad tests passed: off by default, native user close, one cold attempt, startup/no-fill rejection, no retry, stale navigation/background, unsupported')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
