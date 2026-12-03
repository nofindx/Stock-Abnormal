// In-page stack with a short, platform-style horizontal transition. Business
// controllers keep their state; only the screen shell is animated.
const MOTION_MS = 300
const HOME_PAGE = 'pages/stock/index'
const ROUTES = {
  'pages/rules/index': { kind: 'rules', title: '规则说明' },
  'pages/monitor/index': { kind: 'monitor', title: '重点监控' },
  'pages/prediction/index': { kind: 'prediction', title: '异动预测' },
  'pages/detail/index': { kind: 'stock', title: '个股详情' },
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
function update(root, motion = root._secondaryMotion) {
  const entries = root._secondaryEntries
  const top = entries[entries.length - 1]
  const rootIndex = ['pages/stock/index', 'pages/my/index'].indexOf(root.route)
  const show = Boolean(top || motion)
  // CSS owns explicit push/pop. The official container owns system Back.
  // Open/reopen instantly around CSS or restored parents, but keep its native
  // leave animation armed while idle instead of leaving duration at zero.
  const containerDuration = !show || !root.data.secondaryOpen ? 0 : MOTION_MS
  // A final programmatic pop can enqueue afterleave. If a new screen opens
  // before that event arrives, it must not be mistaken for a fresh system Back.
  if (root.data.secondaryOpen && !show) root._secondaryProgrammaticLeaves = (root._secondaryProgrammaticLeaves || 0) + 1
  root.setData({ secondaryOpen: show, secondaryContainerDuration: containerDuration, secondaryViews: motion ? motion.views : entries,
    secondaryTitle: top ? top.title : '', secondaryTopId: top ? top.id : '', secondaryMenuIndex: rootIndex,
    secondaryMotion: motion ? motion.kind : '', secondaryOutgoingId: motion ? motion.outgoingId : '',
    secondaryMotionId: motion ? motion.id : '', secondaryBusy: Boolean(motion) })
  const menu = root.getTabBar && root.getTabBar()
  // Keep the actual native custom-tabbar visible. Hiding only its content
  // leaves a blank native layer above an in-container duplicate menu.
  if (menu) menu.setData({ hide: Boolean(!top && root.data.watchMenu), selected: rootIndex })
}
function finishMotion(root, completed = true, resume = true) {
  const motion = root._secondaryMotion
  if (!motion) return
  clearTimeout(motion.timer)
  root._secondaryMotion = null
  update(root)
  if (resume && motion.kind === 'pop' && !root._secondaryEntries.length && !root._secondaryHostHidden
      && currentHost() === root && root._secondaryRootShow) root._secondaryRootShow.call(root)
  motion.resolve(completed)
}
function animate(root, kind, views, outgoingId, animatedId) {
  const motion = { id: 'motion-' + (++sequence), kind, views, outgoingId, animatedId, started: Date.now() }
  const promise = new Promise(resolve => { motion.resolve = resolve })
  root._secondaryMotion = motion
  // Fallback also releases the touch guard if animationend is absent on a client.
  motion.timer = setTimeout(() => { if (root._secondaryMotion === motion) finishMotion(root) }, MOTION_MS + 50)
  update(root, motion)
  return promise
}
function open(url) {
  const root = currentHost(), target = parseUrl(url)
  if (!root || !target) return null
  if (root._secondaryMotion || root._secondarySystemEntry) return Promise.resolve(false)
  if ((root._secondaryEntries || []).length >= 8) { wx.showToast({ title: '请先返回上一级页面', icon: 'none' }); return Promise.resolve(false) }
  if (!root._secondaryEntries.length && root._secondaryRootHide) root._secondaryRootHide.call(root)
  root._launchAdNavigationVersion = (root._launchAdNavigationVersion || 0) + 1
  let title = ROUTES[target.route].title
  if (target.route === 'pages/privacy/index') title = target.options.kind === 'user' ? '用户协议' : target.options.kind === 'privacy' ? '隐私协议' : title
  const entry = { id: 'secondary-' + (++sequence), route: target.route, kind: ROUTES[target.route].kind, title, options: target.options }
  const previous = root._secondaryEntries.slice(-1)[0]
  root._secondaryEntries = [...root._secondaryEntries, entry]
  return animate(root, 'push', root._secondaryEntries, previous ? previous.id : '', entry.id)
}
function pop(delta = 1) {
  const root = currentHost()
  if (!root || !root._secondaryEntries.length) return null
  if (root._secondaryMotion || root._secondarySystemEntry) return Promise.resolve(false)
  const views = root._secondaryEntries
  const outgoing = views[views.length - 1]
  root._secondaryEntries = root._secondaryEntries.slice(0, Math.max(0, root._secondaryEntries.length - delta))
  // Retain just the closing shell until it has moved offscreen, then detach it.
  return animate(root, 'pop', [...root._secondaryEntries, outgoing], outgoing.id, outgoing.id)
}
function clear(root = currentHost()) {
  if (!root || !root._secondaryEntries || (!root._secondaryEntries.length && !root._secondaryMotion)) return
  finishMotion(root, false, false)
  root._secondarySystemEntry = null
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
    data: { ...definition.data, secondaryOpen: false, secondaryContainerDuration: 0, secondaryViews: [], secondaryTitle: '', secondaryTopId: '', secondaryMenuIndex: 0,
      secondaryMotion: '', secondaryOutgoingId: '', secondaryMotionId: '', secondaryBusy: false },
    onLoad(options) {
      this._secondaryHostReady = true; this._secondaryEntries = []; this._secondaryControllers = new Map()
      this._secondaryProgrammaticLeaves = 0
      this._secondarySystemEntry = null
      this._secondaryRootShow = definition.onShow; this._secondaryRootHide = definition.onHide
      const result = definition.onLoad && definition.onLoad.call(this, options)
      if (this.route !== HOME_PAGE) {
        const shared = require('./share-entry').parseShareEntry(options)
        if (shared) { getApp().globalData.pendingStock = null; return open('/pages/detail/index?from=stock_share&ts_code=' + encodeURIComponent(shared.ts_code)) }
      }
      return result
    },
    onShow() {
      this._secondaryHostHidden = false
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
      this._secondaryHostHidden = true
      finishMotion(this, true, false)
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
    onSecondaryMotionEnd(event) {
      const motion = this._secondaryMotion
      if (!motion || event.target.id !== event.currentTarget.id
          || event.currentTarget.dataset.entry !== motion.animatedId
          || event.currentTarget.dataset.motion !== motion.id || Date.now() - motion.started < MOTION_MS - 20) return
      finishMotion(this)
    },
    blockSecondaryTouch() {},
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
      if (this._secondaryProgrammaticLeaves > 0) { this._secondaryProgrammaticLeaves--; return }
      if (!this._secondaryEntries.length) { this._secondarySystemEntry = null; finishMotion(this); return }
      const top = this._secondaryEntries.slice(-1)[0]
      if (this._secondarySystemEntry !== top.id) { this._secondarySystemEntry = null; return }
      this._secondarySystemEntry = null
      // The native gesture has already moved the departing container offscreen.
      // Remove that shell now; replaying pop() remounts and slides it a second
      // time, producing a ghost of the page the user has just dismissed.
      const motion = this._secondaryMotion
      if (motion) { clearTimeout(motion.timer); this._secondaryMotion = null; motion.resolve(true) }
      this._secondaryEntries = this._secondaryEntries.slice(0, -1)
      const parent = this._secondaryEntries.slice(-1)[0]
      this.setData({ secondaryOpen: false, secondaryContainerDuration: 0, secondaryViews: this._secondaryEntries,
        secondaryTopId: parent ? parent.id : '', secondaryMotion: '', secondaryMotionId: '',
        secondaryOutgoingId: '', secondaryBusy: false }, () => {
        update(this)
        if (!parent && !this._secondaryHostHidden && this._secondaryRootShow) this._secondaryRootShow.call(this)
      })
    },
    onSecondaryContainerBeforeLeave() {
      if (this._secondaryProgrammaticLeaves > 0) return
      const top = this._secondaryEntries.slice(-1)[0]
      this._secondarySystemEntry = top ? top.id : null
    },
    onSecondaryContainerEnter() {
      if (this.data.secondaryOpen && !this._secondarySystemEntry && this.data.secondaryContainerDuration !== MOTION_MS) {
        this.setData({ secondaryContainerDuration: MOTION_MS })
      }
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
    const destination = require('./share-entry').parseShareEntry(options) ? 'pages/detail/index' : route
    getApp().globalData.pendingStock = null
    wx.switchTab({ url: '/' + HOME_PAGE, success: () => open('/' + destination + (params ? '?' + params : '')),
      fail: () => wx.showToast({ title: '页面打开失败，请重试', icon: 'none' }) })
  } }
}
module.exports = { HOME_PAGE, ROUTES, currentHost, logicalPages, open, pop, clear, registerController, removeController, withSecondaryHost, legacyEntry }
