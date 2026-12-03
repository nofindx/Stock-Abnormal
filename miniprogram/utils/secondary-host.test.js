const assert = require('node:assert/strict')
const secondary = require('./secondary-host')
const { inlinePage } = require('./inline-page-component')
const { openStockDetail } = require('./stock-navigation')
const { openBusinessPage, openMainPage } = require('./page-navigation')
const { openDocument } = require('./document-navigation')
const lifecycle = [], nativeCalls = []
const menuState = {}
let physical = [], pullCount = 0
const state = { globalData: {} }
global.getCurrentPages = () => physical
global.getApp = () => state
global.wx = {
  showToast() {}, stopPullDownRefresh() {},
  navigateTo() { throw Error('ordinary secondary flow must not call native navigateTo') },
  navigateBack() { throw Error('ordinary secondary flow must not call native navigateBack') },
  switchTab(options) { nativeCalls.push(options.url); physical = [root]; options.success() }
}
const rootDefinition = secondary.withSecondaryHost({
  data: {}, onShow() { lifecycle.push('root:show') }, onHide() { lifecycle.push('root:hide') },
  onPullDownRefresh() { pullCount++ }, onShareAppMessage() { return { path: '/pages/stock/index' } }
})
const root = { ...rootDefinition, route: 'pages/stock/index', data: { ...rootDefinition.data },
  getTabBar() { return { setData(values) { Object.assign(menuState, values) } } },
  setData(values, callback) {
    const backWasOpen = this.data.secondaryBackOpen
    Object.assign(this.data, values)
    if ('secondaryBackOpen' in values && values.secondaryBackOpen !== backWasOpen) {
      const event = { currentTarget: { dataset: { epoch: this.data.secondaryBackEpoch } } }
      queueMicrotask(() => {
        if (values.secondaryBackOpen) this.onSecondaryContainerEnter(event)
        else { this.onSecondaryContainerBeforeLeave(event); this.onSecondaryContainerLeave(event) }
      })
    }
    for (const [id, controller] of [...(this._secondaryControllers || new Map())]) {
      const entry = this.data.secondaryViews.find(entry => entry.id === id)
      if (!entry) { controller._definition.lifetimes.detached.call(controller); continue }
      const active = id === this.data.secondaryTopId
      controller.properties.active = active
      controller._definition.observers.active.call(controller, active)
    }
    if (callback) callback()
  }
}
function mount(route) {
  const entry = root._secondaryEntries.at(-1)
  const definition = inlinePage(() => ({
    data: { rows: [], inputs: [] },
    onLoad(options) { this.options = options; lifecycle.push(route + ':load') },
    onShow() { lifecycle.push(route + ':show') },
    onHide() { lifecycle.push(route + ':hide') },
    onUnload() { lifecycle.push(route + ':unload') },
    onPullDownRefresh() { this.pulls = (this.pulls || 0) + 1; return Promise.resolve() },
    onShareAppMessage() { return { path: '/pages/detail/index?ts_code=600825.SH' } }
  }), route)
  const controller = { ...definition.methods, _definition: definition, data: { ...definition.data },
    properties: { entryId: entry.id, entryOptions: entry.options, active: true },
    setData(values) { Object.assign(this.data, values) }
  }
  definition.lifetimes.attached.call(controller)
  return controller
}
async function run() {
  physical = [root]; root.onLoad({}); root.onShow()
  const firstOpen = openBusinessPage('pages/monitor/index')
  assert.equal(root.data.secondaryMotion, 'push')
  assert.equal(root.data.secondaryBusy, true)
  assert.equal(await secondary.open('/pages/prediction/index'), false, 'unrelated taps are ignored while moving')
  await firstOpen
  assert.equal(root.data.secondaryBusy, false)
  assert.equal(root.data.secondaryBackOpen, true, 'the singleton interceptor is armed independently of the visible stack')
  assert.equal(menuState.hide, false, 'secondary screens keep the actual native menu visible')
  const monitor = mount('pages/monitor/index')
  monitor.data.rows = [{ ts_code: '600825.SH' }]; monitor.scrollTop = 152
  const opening = openStockDetail({ ts_code: '600825.SH' })
  assert.equal(await openStockDetail({ ts_code: '600825.SH' }), true)
  assert.equal(root._secondaryEntries.length, 2, 'double tap before mount cannot stack another detail')
  await opening
  const detail = mount('pages/detail/index')
  detail.data.inputs = ['5', '1']
  assert.equal(monitor._secondaryShown, false)
  assert.equal(detail._secondaryShown, true)
  assert.deepEqual(secondary.logicalPages(), [root, monitor, detail])
  assert.equal(root.onShareAppMessage().path, '/pages/detail/index?ts_code=600825.SH')
  await root.onPullDownRefresh()
  assert.equal(detail.pulls, 1); assert.equal(pullCount, 0, 'hidden root cannot refresh instead of active detail')
  await openDocument('privacy'); const privacy = mount('pages/privacy/index')
  assert.equal(privacy.options.kind, 'privacy'); assert.equal(detail._secondaryShown, false)
  const closePrivacy = root.closeSecondary()
  assert.equal(root.data.secondaryMotion, 'pop')
  assert(root.data.secondaryViews.some(entry => entry.id === privacy.properties.entryId), 'closing screen survives until animation ends')
  assert.equal(privacy._secondaryShown, false, 'closing screen is inactive immediately')
  assert.equal(detail._secondaryShown, true)
  await closePrivacy
  assert.equal(detail._secondaryShown, true); assert.deepEqual(detail.data.inputs, ['5', '1'])
  assert.equal(root._secondaryControllers.has(privacy.properties.entryId), false)
  await root.closeSecondary()
  assert.equal(secondary.logicalPages().at(-1), monitor, 'return restores the same source instance')
  assert.equal(monitor.scrollTop, 152); assert.deepEqual(monitor.data.rows, [{ ts_code: '600825.SH' }])
  await openStockDetail({ ts_code: '600825.SH' }); mount('pages/detail/index')
  await openBusinessPage('pages/monitor/index')
  assert.equal(secondary.logicalPages().at(-1), monitor, 'existing list is reused without another mount')
  await openDocument('user'); mount('pages/privacy/index')
  const epoch = root._secondaryBackEpoch
  const backEvent = { currentTarget: { dataset: { epoch } } }
  root.onSecondaryContainerBeforeLeave(backEvent)
  assert.equal(root.data.secondaryMotion, 'pop', 'system Back starts the same single shell transition as header Back')
  assert.equal(root.data.secondaryTopId, monitor.properties.entryId, 'source is visible from the FIRST exit frame')
  assert.equal(root.data.secondaryOpen, true, 'the visual stack never closes between detail and source')
  assert.equal(root.data.secondaryViews.length, 2, 'only the outgoing shell and the source remain visible during exit')
  assert.equal(await secondary.open('/pages/prediction/index'), false)
  assert.equal(await secondary.pop(), false, 'another Back cannot pop twice during exit')
  root.onSecondaryContainerLeave(backEvent)
  assert.equal(root.data.secondaryMotion, 'pop', 'native afterleave must not finish or replay the independent visual transition')
  const restoredDepth = root._secondaryEntries.length
  root.onSecondaryContainerLeave(backEvent)
  assert.equal(root._secondaryEntries.length, restoredDepth)
  await new Promise(resolve => setTimeout(resolve, 370))
  assert.equal(root.data.secondaryViews.length, 1)
  assert.equal(secondary.logicalPages().at(-1), monitor)
  assert.equal(root.data.secondaryBackOpen, true)
  assert.equal(root._secondaryControllers.size, 1)
  root.onSecondaryContainerBeforeLeave(backEvent)
  assert.equal(root._secondaryEntries.length, 1, 'a stale interceptor epoch cannot pop a newer level')
  await root.closeSecondary()
  assert.deepEqual(secondary.logicalPages(), [root]); assert.equal(root.data.secondaryOpen, false)
  assert.equal(root._secondaryControllers.size, 0)
  // A delayed callback from the last programmatic close cannot dismiss a new page.
  await openDocument('user'); mount('pages/privacy/index')
  const oldEpoch = root._secondaryBackEpoch
  await root.closeSecondary()
  const reopening = openDocument('privacy')
  root.onSecondaryContainerLeave({ currentTarget: { dataset: { epoch: oldEpoch } } })
  await reopening
  assert.equal(root._secondaryEntries.length, 1)
  await root.closeSecondary()
  await root.onPullDownRefresh(); assert.equal(pullCount, 1)
  await openBusinessPage('pages/prediction/index'); mount('pages/prediction/index')
  await openMainPage('pages/stock/index')
  assert.deepEqual(secondary.logicalPages(), [root]); assert.equal(root._secondaryControllers.size, 0)
  assert.deepEqual(nativeCalls, [], 'in-page entry/back never changes the native page stack')
  await openDocument('rules'); const rules = mount('pages/rules/index')
  assert.equal(root.data.secondaryTitle, '规则说明')
  await root.closeSecondary()
  assert.equal(root._secondaryControllers.has(rules.properties.entryId), false)
  const interrupted = secondary.open('/pages/monitor/index')
  await openMainPage('pages/stock/index')
  assert.equal(await interrupted, false, 'menu switch cancels motion and releases pending navigation')
  assert.equal(root.data.secondaryBusy, false)
  assert.equal(root._secondaryMotion, null)
  await new Promise(resolve => setTimeout(resolve, 370))
  assert.deepEqual(secondary.logicalPages(), [root], 'cancelled timer cannot reopen a removed screen')
  // Every supported secondary route uses the same source-preserving exit.
  for (const route of ['pages/monitor/index', 'pages/prediction/index']) {
    await openBusinessPage(route); const source = mount(route)
    source.data.rows = [{ retained: true }]; source.scrollTop = 240
    await openStockDetail({ ts_code: '600825.SH' }); mount('pages/detail/index')
    const event = { currentTarget: { dataset: { epoch: root._secondaryBackEpoch } } }
    root.onSecondaryContainerBeforeLeave(event)
    assert.equal(root.data.secondaryTopId, source.properties.entryId)
    assert.equal(source._secondaryShown, true)
    root.onSecondaryContainerLeave(event)
    await new Promise(resolve => setTimeout(resolve, 370))
    assert.equal(secondary.logicalPages().at(-1), source)
    assert.equal(source.scrollTop, 240); assert.deepEqual(source.data.rows, [{ retained: true }])
    await root.closeSecondary()
  }
  for (const kind of ['rules', 'user', 'privacy']) {
    await openDocument(kind); mount(kind === 'rules' ? 'pages/rules/index' : 'pages/privacy/index')
    const event = { currentTarget: { dataset: { epoch: root._secondaryBackEpoch } } }
    root.onSecondaryContainerBeforeLeave(event); root.onSecondaryContainerLeave(event)
    await new Promise(resolve => setTimeout(resolve, 370))
    assert.deepEqual(secondary.logicalPages(), [root]); assert.equal(root.data.secondaryOpen, false)
  }
  // Historical/cold URLs establish a root, then use the same in-page flow.
  const legacy = secondary.legacyEntry({ onLoad() { throw Error('forwarded legacy controller must not initialize') },
    onShow() { throw Error('forwarded legacy controller must not start timers') } }, 'pages/detail/index')
  const oldPage = { ...legacy, route: 'pages/detail/index' }; physical = [oldPage]
  oldPage.onLoad({ ts_code: '600825.SH', from: 'stock_share' }); oldPage.onShow()
  assert.deepEqual(nativeCalls, ['/pages/stock/index'])
  assert.equal(root._secondaryEntries.at(-1).options.ts_code, '600825.SH')
  secondary.clear(root)
  const oldRules = { ...secondary.legacyEntry({}, 'pages/rules/index'), route: 'pages/rules/index' }
  physical = [oldRules]; oldRules.onLoad({ from: 'stock_share', ts_code: '600825.SH' })
  assert.equal(root._secondaryEntries.at(-1).route, 'pages/detail/index', 'historical Rules share URL still opens the default stock detail')
  secondary.clear(root)
  physical = [oldRules]; oldRules.onLoad({})
  assert.equal(root._secondaryEntries.at(-1).route, 'pages/rules/index', 'direct Rules URL remains a secondary view')
  secondary.clear(root)
  assert.equal(lifecycle.filter(v => v === 'pages/monitor/index:load').length, lifecycle.filter(v => v === 'pages/monitor/index:unload').length)
  console.log('secondary stack tests passed: 300ms push/pop, rapid taps, cancellation, nested/system back, state/lifecycle retention, cleanup and legacy entry')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
