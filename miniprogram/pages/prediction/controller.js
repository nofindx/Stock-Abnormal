// 规则测算页面：只请求后端批量快照，不在前端逐票扫描或模拟刷新。
const { createRewardedAccess } = require('../../utils/rewarded-access')
const { client: adsConfig } = require('../../utils/ads-config')
const { businessBoundaryKey: predictionBoundaryKey, startBoundaryWatch, stopBoundaryWatch } = require('../../utils/business-boundary')
const { openStockDetail } = require('../../utils/stock-navigation')
const { TOOL_DISCLAIMER, measurementText } = require('../../utils/tool-copy')

function isIntradayRefreshResult(result = {}) {
  const quality = result.dataQuality || {}
  return result.refreshStatus === 'applied' && (quality.intraday === true || result.dataStage === 'realtime')
}

function normalizeItems(items = [], scope = 'today') {
  const ruleLabels = {
    severe_30d: '30日异动',
    severe_10d: '10日异动',
    ordinary_3d: '普通异动',
    same_direction_10d: '10日同向',
  }
  return items.map((item, index) => {
    const rawChange = item.change == null || item.change === '' ? '' : String(item.change)
    const change = /^[-+]?0\.00%$/.test(rawChange) && !item.changeSource ? '--' : (rawChange || '--')
    const triggered = Boolean(item.triggered || item.cardTone === 'triggered')
    const deviationLabel = item.deviationLabel || item.deviation || '--'
    const triggerValue = item.triggerValue || '--'
    const window = item.predictionWindow || item.deviationWindow || ''
    const riskTone = item.ruleKey === 'ordinary_3d' ? 'ordinary' : 'severe'
    return { ...item, deviationLabel, triggerValue, ruleLabel: measurementText(item.ruleLabel || ruleLabels[item.ruleKey] || item.rule || '规则测算'), triggered, todayTriggered: scope === 'today' && triggered, riskTone, showCurrentChange: scope !== 'next_day', alertText: triggered ? (item.alertText || '已触发') : '', cardTone: triggered ? 'triggered' : '', predictionKey: item.predictionKey || `${item.ts_code || index}-${item.ruleKey || window || index}`, change, changeClass: change === '--' ? 'neutral' : (change[0] === '-' ? 'down' : 'up') }
  })
}

function formatUpdatedAt(value) {
  return String(value || '').replace('T', ' ')
}

function refreshFailureMessage(result = {}) {
  if (result.refresh_state === 'failed' || result.refreshStatus === 'failed') {
    return result.result_state === 'stale'
      ? '实时行情刷新失败，当前保留上次数据（可能已过期），请手动重试'
      : '实时行情刷新失败，请手动重试'
  }
  if (result.result_state === 'stale' || result.stale === true) return '当前显示上次数据（可能已过期），请手动刷新'
  return measurementText(result.error)
}

function nextDayButtonState(state = {}) {
  const available = state.nextDayAvailable === true && state.dataUnavailable !== true
  const reason = measurementText(state.nextDayReason || '')
  const tradingBlocked = !available && /交易时间内暂不开放次日(?:预测|测算)/.test(reason)
  const label = state.nextUnlocking ? '解锁中…' : tradingBlocked ? '次日测算（交易中）'
    : available && state.nextRewarded === true && state.nextUnlocked !== true ? '次日测算（待解锁）'
      : '次日测算'
  return { nextDayTabLabel: label, nextDayTabDisabled: !available || state.nextUnlocking === true }
}

function preserveItemOrder(currentItems, nextItems) {
  const nextByKey = new Map(nextItems.map(item => [item.predictionKey, item]))
  const ordered = currentItems.map(item => nextByKey.get(item.predictionKey)).filter(Boolean)
  const existingKeys = new Set(currentItems.map(item => item.predictionKey))
  return ordered.concat(nextItems.filter(item => !existingKeys.has(item.predictionKey)))
}

const predictionMemory = { boundary: '', views: {} }

function createPredictionPage() {
  const { getPredictions, getNextPredictionStatus, refreshPredictions } = require('../../utils/api')
  return {
  data: { showBusinessEntries: false, showToolDisclaimer: true, toolDisclaimer: TOOL_DISCLAIMER, scope: 'today', items: [], refreshing: false, loading: false, error: '', quoteUpdatedAt: '', dataQuality: {}, dataUnavailable: false, nextDayAvailable: false, nextDayReason: '', nextRewarded: false, nextUnlocked: false, nextUnlocking: false, nextDayTabLabel: '次日测算', nextDayTabDisabled: true },
  setNextDayState(patch, callback) {
    const next = { ...this.data, ...patch }
    this.setData({ ...patch, ...nextDayButtonState(next) }, callback)
  },
  onLoad() {
    this._predictionDisposed = false
    this._nextAccess = createRewardedAccess()
    const currentBoundary = predictionBoundaryKey()
    if (predictionMemory.boundary !== currentBoundary) { predictionMemory.boundary = currentBoundary; predictionMemory.views = {} }
    this._scopeViews = { ...predictionMemory.views }
    adsConfig.policy('prediction_next').then(policy => { if (!this._predictionDisposed) this.setNextDayState({ nextRewarded: policy.mode === 'rewarded' && policy.ready }) })
    // Recreated secondary pages reuse the same-phase view. Only a genuinely
    // first visit performs automatic S2; later quote updates are manual.
    this._predictionBoundaryKey = predictionBoundaryKey()
    const initialBoundary = this._predictionBoundaryKey
    const cached = this.cachedScope('today')
    this.initialLoad = cached ? this.enterPredictionScope('today') : this.loadData().then((result) => {
      if (result && initialBoundary === this._predictionBoundaryKey && initialBoundary === predictionBoundaryKey() && result.realtimeRefreshAllowed && this.data.scope === 'today') return this.refresh({ reuseContext: true })
      return result
    })
    return this.initialLoad
  },
  onShow() {
    startBoundaryWatch(this, this.checkTimeBoundary)
  },
  checkTimeBoundary() {
    const boundary = predictionBoundaryKey()
    if (this._predictionBoundaryKey && boundary !== this._predictionBoundaryKey) {
      this._predictionBoundaryKey = boundary
      this._scopeViews = {}
      predictionMemory.boundary = boundary; predictionMemory.views = {}
      // Business-boundary changes replace S1 only. S2 remains first-open/manual.
      this.readResult = null
      this.setNextDayState({ items: [], quoteUpdatedAt: '', dataQuality: {}, dataUnavailable: false, refreshing: false, nextDayAvailable: false, nextDayReason: '', nextUnlocked: false })
      return this.loadData()
    }
  },
  switchScope(event) {
    const scope = event.currentTarget.dataset.scope
    if (!['today', 'next_day'].includes(scope)) return
    if (this._predictionBoundaryKey && this._predictionBoundaryKey !== predictionBoundaryKey()) {
      return Promise.resolve(this.checkTimeBoundary()).then(() => this.switchScope(event))
    }
    if (scope === 'today') this._nextIntent = (this._nextIntent || 0) + 1
    if (scope === 'next_day' && (!this.data.nextDayAvailable || this.data.dataUnavailable)) {
      const reason = measurementText(this.data.nextDayReason || '收盘数据准备后开放')
      if (!/交易时间内暂不开放次日(?:预测|测算)/.test(reason)) {
        wx.showToast({ title: reason, icon: 'none' })
      }
      return
    }
    if (scope === this.data.scope) return
    if (scope === 'next_day') return this.unlockNextPrediction()
    return this.enterPredictionScope(scope)
  },
  cachedScope(scope) {
    const cached = (this._scopeViews || {})[scope]
    return cached && cached.boundary === predictionBoundaryKey() ? cached : null
  },
  saveScopeView(scope) {
    if (!this._scopeViews) this._scopeViews = {}
    if (!this.readResult || this.data.dataUnavailable) { delete this._scopeViews[scope]; delete predictionMemory.views[scope]; return }
    this._scopeViews[scope] = { boundary: predictionBoundaryKey(), result: this.readResult,
      view: { nextDayAvailable: this.data.nextDayAvailable, nextDayReason: this.data.nextDayReason, items: this.data.items, quoteUpdatedAt: this.data.quoteUpdatedAt,
        dataQuality: this.data.dataQuality, dataUnavailable: this.data.dataUnavailable, error: this.data.error } }
    if (!this._predictionDisposed && predictionMemory.boundary === predictionBoundaryKey()) predictionMemory.views[scope] = this._scopeViews[scope]
  },
  enterPredictionScope(scope) {
    // Invalidate pending S1/S2 even when restoring a cached view without a read.
    this.readRequestId = (this.readRequestId || 0) + 1
    const cached = this.cachedScope(scope)
    if (cached) {
      this.readResult = cached.result
      this.setNextDayState({ ...cached.view, scope, loading: false, refreshing: false })
      getApp().globalData.lastPredictionRefresh = cached.result.quoteUpdatedAt || null
      return Promise.resolve(cached.result)
    }
    this.readResult = null
    this.setData({ scope, items: [], quoteUpdatedAt: '', dataQuality: {}, dataUnavailable: false, refreshing: false, error: '' })
    return this.loadData()
  },
  async unlockNextPrediction() {
    if (this.data.nextUnlocking) return
    const intent = this._nextIntent = (this._nextIntent || 0) + 1
    const boundary = predictionBoundaryKey()
    const activityVersion = this._inlineActivityVersion
    const current = () => !this._predictionDisposed && intent === this._nextIntent && boundary === predictionBoundaryKey()
      && (!this._inlineComponent || this.properties.active && activityVersion === this._inlineActivityVersion)
    if (!this._nextAccess) this._nextAccess = createRewardedAccess()
    this.setNextDayState({ nextUnlocking: true })
    try {
      const policy = await adsConfig.policy('prediction_next')
      if (!current()) return
      this.setNextDayState({ nextRewarded: policy.mode === 'rewarded' && policy.ready })
      // Free configuration preserves the existing API path and legacy compatibility.
      if (policy.mode === 'free') return this.enterPredictionScope('next_day')
      const cached = this.cachedScope('next_day')
      if (cached && this._nextAccess.has('prediction_next', cached.result.targetTradeDate)) {
        this._nextTarget = cached.result.targetTradeDate
        this.setNextDayState({ nextUnlocked: true })
        return this.enterPredictionScope('next_day')
      }
      const status = await getNextPredictionStatus()
      if (!current()) return
      if (!status.available) {
        if (this._scopeViews) delete this._scopeViews.next_day
        delete predictionMemory.views.next_day
        this._nextAccess.reset()
        this.setNextDayState({ nextUnlocked: false })
        wx.showToast({ title: measurementText(status.reason || '次日测算数据暂不可用'), icon: 'none' }); return
      }
      const target = status.targetTradeDate
      if (this._nextTarget && this._nextTarget !== target) {
        this._nextAccess.reset()
        this.setNextDayState({ nextUnlocked: false })
      }
      this._nextTarget = target
      const allowed = await this._nextAccess.request('prediction_next', target, current)
      if (!allowed || !current()) return
      const latest = await getNextPredictionStatus()
      if (!current()) return
      if (!latest.available || latest.targetTradeDate !== target) {
        if (this._scopeViews) delete this._scopeViews.next_day
        delete predictionMemory.views.next_day
        this._nextAccess.reset()
        this.setNextDayState({ nextUnlocked: false })
        wx.showToast({ title: '测算日期或状态已更新，请重新进入', icon: 'none' }); return
      }
      this.setNextDayState({ nextUnlocked: true })
      return this.enterPredictionScope('next_day')
    } catch (_) {
      if (current()) wx.showToast({ title: '次日状态读取失败，请稍后重试', icon: 'none' })
    } finally {
      if (!this._predictionDisposed) this.setNextDayState({ nextUnlocking: false })
    }
  },
  returnToTodayIfClosed(result, scope) {
    if (scope !== 'next_day' || result.nextDayAvailable !== false) return false
    this.readResult = null
    if (this._scopeViews) delete this._scopeViews.next_day
    delete predictionMemory.views.next_day
    if (this._nextAccess) this._nextAccess.reset()
    this.setNextDayState({ scope: 'today', items: [], quoteUpdatedAt: '', dataQuality: {}, dataUnavailable: false, refreshing: false, nextUnlocked: false, nextDayAvailable: false, nextDayReason: measurementText(result.nextDayReason) })
    return true
  },
  loadData() {
    const scope = this.data.scope
    const boundary = predictionBoundaryKey()
    const requestId = this.readRequestId = (this.readRequestId || 0) + 1
    this.setData({ loading: true, error: '' })
    return getPredictions(scope).then((result) => {
      if (requestId !== this.readRequestId || scope !== this.data.scope || boundary !== predictionBoundaryKey()) return null
      if (result.nextDayAvailable === false) { if (this._scopeViews) delete this._scopeViews.next_day; delete predictionMemory.views.next_day }
      if (this.returnToTodayIfClosed(result, scope)) return this.loadData()
      if (scope === 'next_day' && this.data.nextRewarded && result.targetTradeDate !== this._nextTarget) {
        if (this._nextAccess) this._nextAccess.reset()
        this.setNextDayState({ scope: 'today', items: [], loading: false, nextUnlocked: false, nextDayAvailable: false, nextDayReason: '' })
        return this.loadData()
      }
      this.readResult = result
      const quoteUpdatedAt = formatUpdatedAt(result.quoteUpdatedAt)
      this.setNextDayState({ items: normalizeItems(result.items, this.data.scope), quoteUpdatedAt, dataQuality: result.dataQuality || {}, dataUnavailable: Boolean(result.dataUnavailable), loading: false, refreshing: false, error: refreshFailureMessage(result), nextDayAvailable: result.nextDayAvailable === true, nextDayReason: measurementText(result.nextDayReason) })
      getApp().globalData.lastPredictionRefresh = result.quoteUpdatedAt || null
      this.saveScopeView(scope)
      return result
    }).catch(() => {
      if (requestId !== this.readRequestId || scope !== this.data.scope) return
      this.setNextDayState({ loading: false, error: '测算数据暂时不可用，请稍后重试', nextDayAvailable: false, nextDayReason: '次日测算数据暂不可用' })
    })
  },
  refresh(options = {}) {
    if (this._predictionBoundaryKey && this._predictionBoundaryKey !== predictionBoundaryKey()) {
      return Promise.resolve(this.checkTimeBoundary()).then(() => this.refresh(options))
    }
    if (this.data.refreshing || this.data.loading) return Promise.resolve()
    this.setData({ refreshing: true, error: '' })
    const scope = this.data.scope
    const boundary = predictionBoundaryKey()
    const requestId = this.readRequestId
    const onS1 = result => {
      if (requestId !== this.readRequestId || scope !== this.data.scope || boundary !== predictionBoundaryKey()) return
      if (scope === 'next_day' && (result.nextDayAvailable === false ||
          this.data.nextRewarded && result.targetTradeDate !== this._nextTarget)) return
      this.readResult = result
      this.setNextDayState({ items: preserveItemOrder(this.data.items, normalizeItems(result.items, scope)),
        quoteUpdatedAt: formatUpdatedAt(result.quoteUpdatedAt), dataQuality: result.dataQuality || {},
        dataUnavailable: Boolean(result.dataUnavailable), error: refreshFailureMessage(result),
        nextDayAvailable: result.nextDayAvailable === true, nextDayReason: measurementText(result.nextDayReason) })
      getApp().globalData.lastPredictionRefresh = result.quoteUpdatedAt || null
      this.saveScopeView(scope)
    }
    return refreshPredictions(scope, this.readResult, { reuseContext: options.reuseContext === true, onS1 }).then((result) => {
      if (requestId !== this.readRequestId || scope !== this.data.scope || boundary !== predictionBoundaryKey()) return null
      if (result.nextDayAvailable === false) { if (this._scopeViews) delete this._scopeViews.next_day; delete predictionMemory.views.next_day }
      if (this.returnToTodayIfClosed(result, scope)) return this.loadData()
      if (scope === 'next_day' && this.data.nextRewarded && result.targetTradeDate !== this._nextTarget) {
        if (this._nextAccess) this._nextAccess.reset()
        this.setNextDayState({ scope: 'today', items: [], refreshing: false, nextUnlocked: false, nextDayAvailable: false, nextDayReason: '' })
        return this.loadData()
      }
      this.readResult = result
      const items = preserveItemOrder(this.data.items, normalizeItems(result.items, this.data.scope))
      const quoteUpdatedAt = formatUpdatedAt(result.quoteUpdatedAt)
      this.setNextDayState({ refreshing: false, items, quoteUpdatedAt, dataQuality: result.dataQuality || {}, dataUnavailable: Boolean(result.dataUnavailable), error: refreshFailureMessage(result), nextDayAvailable: result.nextDayAvailable === true, nextDayReason: measurementText(result.nextDayReason) })
      getApp().globalData.lastPredictionRefresh = result.quoteUpdatedAt || null
      this.saveScopeView(scope)
      return result
    }).catch(() => {
      if (requestId !== this.readRequestId || scope !== this.data.scope) return null
      this.setData({ refreshing: false, error: '刷新失败，请稍后重试' })
      this.saveScopeView(scope)
      return { refreshStatus: 'failed' }
    })
  },
  onPullDownRefresh() {
    // 手动先取最新已发布名单/事实，再取报价；已加载标签切回只恢复本页内存视图。
    return this.refresh().finally(() => wx.stopPullDownRefresh())
  },
  openStock(event) {
    const stock = this.data.items.find(item => item.ts_code === event.currentTarget.dataset.code)
    if (!stock) return
    return openStockDetail(stock)
  },
  onHide() { stopBoundaryWatch(this) },
  onUnload() {
    this._predictionDisposed = true
    this._scopeViews = {}
    this._nextIntent = (this._nextIntent || 0) + 1
    if (this._nextAccess) this._nextAccess.dispose()
    stopBoundaryWatch(this)
    this.readRequestId = (this.readRequestId || 0) + 1
  },
} }

module.exports = { createPredictionPage, isIntradayRefreshResult, nextDayButtonState, normalizeItems, predictionBoundaryKey, refreshFailureMessage }
