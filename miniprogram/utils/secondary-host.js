// In-page stack with a short, platform-style horizontal transition. Business
// controllers keep their state; only the screen shell is animated.
const MOTION_MS = 300
const HOME_PAGE = 'pages/stock/index'
const ROUTES = {
  'pages/rules/index': { kind: 'rules', title: '规则说明' },
  'pages/monitor/index': { kind: 'monitor', title: '重点监控' },
  'pages/prediction/index': { kind: 'prediction', title: '规则测算' },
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
  const rootIndex = ['pages/stock/index', 'pages/quotes/index', 'pages/my/index'].indexOf(root.route)
  const show = Boolean(top || motion)
  // One empty official container intercepts system Back. Visible screens live
  // outside it: moving a container that encloses the whole stack exposes Home
  // before the source list. Every exit now animates only the outgoing shell.
  let backOpen = root._secondaryBackPhase === 'opening' || root._secondaryBackPhase === 'open'
  if (show && root._secondaryBackPhase === 'closed') {
    root._secondaryBackPhase = 'opening'
    root._secondaryBackEpoch++
    backOpen = true
  } else if (!show && backOpen) {
    // Mark this BEFORE setData: beforeleave may arrive after another view opens.
    root._secondaryBackPhase = 'closing'
    backOpen = false
  }
  root.setData({ secondaryOpen: show, secondaryBackOpen: backOpen, secondaryBackEpoch: root._secondaryBackEpoch,
    secondaryViews: motion ? motion.views : entries,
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
  if (root._secondaryMotion) return Promise.resolve(false)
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
  if (root._secondaryMotion) return Promise.resolve(false)
  const views = root._secondaryEntries
  const outgoing = views[views.length - 1]
  root._secondaryEntries = root._secondaryEntries.slice(0, Math.max(0, root._secondaryEntries.length - delta))
  // Retain just the closing shell until it has moved offscreen, then detach it.
  return animate(root, 'pop', [...root._secondaryEntries, outgoing], outgoing.id, outgoing.id)
}
function clear(root = currentHost()) {
  if (!root || !root._secondaryEntries || (!root._secondaryEntries.length && !root._secondaryMotion)) return
  finishMotion(root, false, false)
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
function isCurrentBackEvent(root, event) {
  const epoch = event && event.currentTarget && event.currentTarget.dataset && event.currentTarget.dataset.epoch
  return epoch === undefined || Number(epoch) === root._secondaryBackEpoch
}
function withSecondaryHost(definition) {
  return {
    ...definition,
    data: { ...definition.data, secondaryOpen: false, secondaryBackOpen: false, secondaryBackEpoch: 0, secondaryViews: [], secondaryTitle: '', secondaryTopId: '', secondaryMenuIndex: 0,
      secondaryMotion: '', secondaryOutgoingId: '', secondaryMotionId: '', secondaryBusy: false },
    onLoad(options) {
      this._secondaryHostReady = true; this._secondaryEntries = []; this._secondaryControllers = new Map()
      this._secondaryBackPhase = 'closed'; this._secondaryBackEpoch = 0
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
    onSecondaryContainerLeave(event) {
      if (!isCurrentBackEvent(this, event) || this._secondaryBackPhase !== 'closing') return
      // afterleave never pops. It only rearms the singleton interceptor; a late
      // or duplicate callback cannot dismiss a newly opened logical page.
      this._secondaryBackPhase = 'closed'
      update(this)
    },
    onSecondaryContainerBeforeLeave(event) {
      if (!isCurrentBackEvent(this, event) || !['open', 'opening'].includes(this._secondaryBackPhase)) return
      this._secondaryBackPhase = 'closing'
      this.setData({ secondaryBackOpen: false })
      // A header pop has already selected its parent. System Back during that
      // motion must not select a grandparent. A push can safely settle first.
      if (this._secondaryMotion && this._secondaryMotion.kind === 'pop') return
      if (currentHost() !== this || this._secondaryHostHidden) return
      finishMotion(this, true, false)
      if (this._secondaryEntries.length) pop(1)
    },
    onSecondaryContainerEnter(event) {
      if (isCurrentBackEvent(this, event) && this._secondaryBackPhase === 'opening') this._secondaryBackPhase = 'open'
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
