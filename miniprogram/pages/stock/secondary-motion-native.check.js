// Real WeChat renderer checks. No browser, production writes or album actions.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const auto = require('miniprogram-automator')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
async function run() {
  const app = await auto.connect({ wsEndpoint: process.env.WECHAT_AUTOMATION_URL || 'ws://127.0.0.1:9423' })
  const frames = [], checks = []
  const waitIdle = async () => {
    for (let n = 0; n < 60; n++) {
      if (await app.evaluate(() => !getCurrentPages().slice(-1)[0].data.secondaryBusy)) return
      await delay(50)
    }
    throw Error('Transition did not release the touch guard')
  }
  const sample = async (action, kind) => {
    const moving = await app.evaluate(action => {
      const r = getCurrentPages().slice(-1)[0]
      if (action === 'open') r.openDocument('privacy')
      else r.closeSecondary()
      return { id: r._secondaryMotion.animatedId, started: r._secondaryMotion.started }
    }, action)
    const page = await app.currentPage(), screen = await page.$('#screen-' + moving.id)
    assert(screen, 'moving screen must mount in the actual page-container')
    await delay(60)
    const [rect, size, duration, transform, data] = await Promise.all([
      screen.offset(), screen.size(), screen.style('animation-duration'), screen.style('transform'), page.data()
    ])
    const frame = { rect: { ...rect, ...size, 'animation-duration': duration, transform }, motion: data.secondaryMotion,
      busy: data.secondaryBusy, elapsed: Date.now() - moving.started, logicalDepth: data.secondaryTopId ? data.secondaryViews.length - (kind === 'pop' ? 1 : 0) : 0,
      renderedDepth: data.secondaryViews.length }
    assert.equal(frame.motion, kind); assert.equal(frame.busy, true)
    assert.equal(frame.rect['animation-duration'], '0.3s')
    assert(frame.rect.left > 0 && frame.rect.left < frame.rect.width,
      'a partial horizontal translation must be visible, not just an animation class: ' + JSON.stringify(frame))
    frames.push(frame)
    await waitIdle()
  }
  try {
    await app.reLaunch('/pages/my/index')
    assert.deepEqual(await app.evaluate(() => getApp().globalData.releaseInfo), require('../../release-info'))
    await sample('open', 'push')
    await sample('open', 'push')
    await sample('close', 'pop')
    let state = await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0]; return {
      depth: r._secondaryEntries.length, rendered: r.data.secondaryViews.length, busy: r.data.secondaryBusy,
      mounted: r._secondaryControllers.size } })
    assert.deepEqual(state, { depth: 1, rendered: 1, busy: false, mounted: 1 })
    checks.push('First/nested push and nested pop translate in the real renderer for300ms; closing shell is then removed')
    await sample('close', 'pop')
    state = await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0]; return {
      depth: r._secondaryEntries.length, open: r.data.secondaryOpen, busy: r.data.secondaryBusy,
      mounted: r._secondaryControllers.size, nativeDepth: getCurrentPages().length } })
    assert.deepEqual(state, { depth: 0, open: false, busy: false, mounted: 0, nativeDepth: 1 })
    checks.push('Last pop returns to the original native tab, without a residual overlay or controller')
    // A missing/late end event is covered by the bounded timer in unit tests;
    // here also check actual container dismissal cannot close two logical levels.
    await sample('open', 'push'); await sample('open', 'push')
    await app.evaluate(() => { const r = getCurrentPages().slice(-1)[0];
      r.setData({ secondaryOpen: false }); return true })
    await delay(800); await waitIdle()
    assert.equal(await app.evaluate(() => getCurrentPages().slice(-1)[0]._secondaryEntries.length), 1)
    checks.push('Actual official-container afterleave restores exactly one parent; hardware/gesture behavior still requires a real device')
    const report = { version: require('../../release-info'), passed: true, executedAtUtc: new Date().toISOString(),
      environment: 'WeChat Developer Tools WebView', realDevice: false, productionWrites: false, frames, checks }
    if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify(report, null, 2) + '\n')
    console.log(JSON.stringify(report, null, 2))
  } finally {
    await app.reLaunch('/pages/stock/index'); await app.disconnect()
  }
}
run().catch(error => {
  if (process.argv[2]) fs.writeFileSync(process.argv[2], JSON.stringify({ passed: false, executedAtUtc: new Date().toISOString(), error: String(error) }, null, 2) + '\n')
  console.error(error); process.exitCode = 1
})
