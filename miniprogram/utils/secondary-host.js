// Zero-duration page-container stack. All business controllers keep their own
// state and lifecycle; entering/returning never invokes native page transitions.
const HOME_PAGE = 'pages/stock/index'
const ROUTES = {
  'pages/monitor/index': { kind: 'monitor', title: '重点监控' },
  'pages/prediction/index': { kind: 'prediction', title: '异动预测' },
  'pages/detail/index': { kind: 'stock', title: '单股计算' },
  'pages/privacy/index': { kind: 'privacy', title: '隐私与用户协议' }
}
let host = null, sequence = 0
function nativePages() { return typeof getCurrentPages === 'function' ? getCurrentPages() : [] }
function currentHost() {
  const native = nativePages().slice(-1)[0]
  return native && native._secondaryHostReady ? native : host && native === host ? host : null
}
function logicalPages() {
  const root = currentHost()
  if (!root) return null
  return [root, ...(root._secondaryEntries || []).map(entry => root._secondaryControllers.get(entry.id)
    || { route: entry.route, data: {}, _secondaryEntryId: entry.id })]
}
function parseUrl(url) {
  const [raw, search = ''] = String(url || '').split('?')
  const route = raw.replace(/^\//, '')
  if (!ROUTES[route]) return null
  const options = {}
  try {
    for (const pair of search.split('&').filter(Boolean)) {
      const [key, value = ''] = pair.split('=')
      options[decodeURIComponent(key)] = decodeURIComponent(value)
    }
  } catch (_) { return null }
  return { route, options }
}
function update(root) {
  const entries = root._secondaryEntries
  const top = entries[entries.length - 1]
  const rootIndex = ['pages/stock/index', 'pages/rules/index', 'pages/my/index'].indexOf(root.route)
  root.setData({ secondaryOpen: Boolean(top), secondaryViews: entries,
    secondaryTitle: top ? top.title : '', secondaryTopId: top ? top.id : '', secondaryMenuIndex: rootIndex })
  const menu = root.getTabBar && root.getTabBar()
  if (menu) menu.setData({ hide: Boolean(top), selected: rootIndex })
}
function open(url) {
  const root = currentHost(), target = parseUrl(url)
  if (!root || !target) return null
  if ((root._secondaryEntries || []).length >= 8) { wx.showToast({ title: '请先返回上一级页面', icon: 'none' }); return Promise.resolve(false) }
  if (!root._secondaryEntries.length && root._secondaryRootHide) root._secondaryRootHide.call(root)
  root._launchAdNavigationVersion = (root._launchAdNavigationVersion || 0) + 1
  let title = ROUTES[target.route].title
  if (target.route === 'pages/privacy/index') title = target.options.kind === 'user' ? '用户协议' : target.options.kind === 'privacy' ? '隐私协议' : title
  const entry = { id: 'secondary-' + (++sequence), route: target.route, kind: ROUTES[target.route].kind, title, options: target.options }
  root._secondaryEntries = [...root._secondaryEntries, entry]
  update(root)
  return Promise.resolve(true)
}
function pop(delta = 1) {
  const root = currentHost()
  if (!root || !root._secondaryEntries.length) return null
  root._secondaryEntries = root._secondaryEntries.slice(0, Math.max(0, root._secondaryEntries.length - delta))
  update(root)
  if (!root._secondaryEntries.length && root._secondaryRootShow) root._secondaryRootShow.call(root)
  return Promise.resolve(true)
}
function clear(root = currentHost()) {
  if (!root || !root._secondaryEntries || !root._secondaryEntries.length) return
  root._secondaryEntries = []
  update(root)
}
function registerController(id, controller) {
  const root = currentHost()
  if (!root || !root._secondaryEntries.some(entry => entry.id === id)) return null
  root._secondaryControllers.set(id, controller)
  return root
}
function removeController(root, id) { if (root && root._secondaryControllers) root._secondaryControllers.delete(id) }
function withSecondaryHost(definition) {
  return {
    ...definition,
    data: { ...definition.data, secondaryOpen: false, secondaryViews: [], secondaryTitle: '', secondaryTopId: '', secondaryMenuIndex: 0 },
    onLoad(options) {
      this._secondaryHostReady = true; this._secondaryEntries = []; this._secondaryControllers = new Map()
      this._secondaryRootShow = definition.onShow; this._secondaryRootHide = definition.onHide
      const result = definition.onLoad && definition.onLoad.call(this, options)
      if (this.route !== HOME_PAGE) {
        const shared = require('./share-entry').parseShareEntry(options)
        if (shared) { getApp().globalData.pendingStock = null; return open('/pages/detail/index?from=stock_share&ts_code=' + encodeURIComponent(shared.ts_code)) }
      }
      return result
    },
    onShow() {
      host = this
      const pending = typeof getApp === 'function' && getApp().globalData.pendingStock
      if (pending && pending.fromShare) {
        getApp().globalData.pendingStock = null
        const top = this._secondaryEntries.slice(-1)[0]
        const active = top && this._secondaryControllers.get(top.id)
        if (active && active.route === 'pages/detail/index') { active.chooseStock(pending); return active._secondaryShow() }
        return open('/pages/detail/index?from=stock_share&ts_code=' + encodeURIComponent(pending.ts_code))
      }
      if (this._secondaryEntries && this._secondaryEntries.length) {
        const active = this._secondaryControllers.get(this._secondaryEntries.slice(-1)[0].id)
        if (active && active._secondaryShow) active._secondaryShow()
        update(this)
      } else if (definition.onShow) return definition.onShow.call(this)
    },
    onReady() {
      const result = definition.onReady && definition.onReady.call(this)
      const app = typeof getApp === 'function' && getApp()
      if (this.route === HOME_PAGE && app && app.tryLaunchAd) app.tryLaunchAd(this)
      return result
    },
    onHide() {
      this._launchAdNavigationVersion = (this._launchAdNavigationVersion || 0) + 1
      for (const controller of (this._secondaryControllers || new Map()).values()) if (controller._secondaryHide) controller._secondaryHide()
      if (definition.onHide) definition.onHide.call(this)
    },
    onUnload() {
      clear(this)
      if (host === this) host = null
      if (definition.onUnload) definition.onUnload.call(this)
    },
    closeSecondary() { return pop(1) },
    onPullDownRefresh() {
      const top = this._secondaryEntries.slice(-1)[0]
      const active = top && this._secondaryControllers.get(top.id)
      if (top) {
        if (active && active.onInlinePullRefresh) return active.onInlinePullRefresh()
        if (typeof wx.stopPullDownRefresh === 'function') wx.stopPullDownRefresh()
        return
      }
      if (definition.onPullDownRefresh) return definition.onPullDownRefresh.call(this)
    },
    onSecondaryContainerLeave() {
      // A system/hardware back dismisses the container. Return one logical
      // level. Align show=false before pop opens the parent; toggling a newly
      // reopened container false/true would emit another leave and pop twice.
      if (!this._secondaryEntries.length) return
      this.setData({ secondaryOpen: false }, () => pop(1))
    },
    onShareAppMessage() {
      const active = this._secondaryEntries.length && this._secondaryControllers.get(this._secondaryEntries.slice(-1)[0].id)
      if (active && active.onShareAppMessage) return active.onShareAppMessage()
      return definition.onShareAppMessage ? definition.onShareAppMessage.call(this) : { path: '/' + HOME_PAGE }
    },
    onShareTimeline() {
      const active = this._secondaryEntries.length && this._secondaryControllers.get(this._secondaryEntries.slice(-1)[0].id)
      return active && active.onShareTimeline ? active.onShareTimeline()
        : definition.onShareTimeline ? definition.onShareTimeline.call(this) : {}
    }
  }
}
function legacyEntry(definition, route) {
  return { ...definition,
  onShow() { if (!this._legacyForwarding && definition.onShow) return definition.onShow.call(this) },
  onHide() { if (!this._legacyForwarding && definition.onHide) return definition.onHide.call(this) },
  onUnload() { if (!this._legacyForwarding && definition.onUnload) return definition.onUnload.call(this) },
  onLoad(options = {}) {
    const actual = nativePages().slice(-1)[0]
    if (actual !== this || this._inlineComponent) return definition.onLoad && definition.onLoad.call(this, options)
    this._legacyForwarding = true
    this._stockDisposed = true
    const params = Object.keys(options).map(key => encodeURIComponent(key) + '=' + encodeURIComponent(options[key])).join('&')
    getApp().globalData.pendingStock = null
    wx.switchTab({ url: '/' + HOME_PAGE, success: () => open('/' + route + (params ? '?' + params : '')),
      fail: () => wx.showToast({ title: '页面打开失败，请重试', icon: 'none' }) })
  } }
}
module.exports = { HOME_PAGE, ROUTES, currentHost, logicalPages, open, pop, clear, registerController, removeController, withSecondaryHost, legacyEntry }
