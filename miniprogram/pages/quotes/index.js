const { withSecondaryHost } = require('../../utils/secondary-host')
const { contentStyle } = require('../../utils/page-layout')
const { catalogue, createQuoteBatch, initialQuote, quoteById, syncLibrary, shouldSyncLibrary } = require('../../utils/quote-library')
const { renderQuoteImage } = require('../../utils/quote-image')
const { ensureQuoteFonts, currentQuoteFonts } = require('../../utils/quote-fonts')
const { saveStockShareImage: saveImageToAlbum } = require('../../utils/stock-share')
const uiConfig = require('../../ui-config')
Page(withSecondaryHost({
  // quotes_top is a layout reserve only; enabling requires a compatible config rollout.
  data: { showBusinessEntries: false, showQuoteLibraryCount: true, hideToolDisclaimer: true, quoteBannerChars: Array.from('交易唯有自渡，务必坚定信仰'), quote: null, quoteBatch: [], quoteIndex: 0, libraryCount: 0, libraryVersion: '', savingQuote: false, syncingLibrary: false, refreshingQuotes: false,
    showQuoteAdPlaceholder: false, quoteAdsEnabled: false, quoteAdVisible: false, quoteFontStyle: '' },
  onLoad(options = {}) {
    const library = catalogue()
    this._quotesDisposed = false; this._quoteIntent = 0; this._quoteActivity = 0
    const shared = quoteById(options.quote_id)
    this._pendingSharedQuoteId = shared ? '' : options.quote_id || ''
    this.setData({ pageLayoutStyle: contentStyle(), libraryCount: library.total, libraryVersion: library.version,
      showQuoteAdPlaceholder: Boolean(uiConfig.showQuoteAdPlaceholders) })
    this.prepareQuoteFonts()
    this.resetQuoteBatch(shared || initialQuote())
  },
  onReady() { this.ensureQuoteCover().catch(() => {}) },
  prepareQuoteFonts() {
    return ensureQuoteFonts(this.data.libraryVersion).then(fonts => {
      this.applyQuoteFonts(fonts)
    })
  },
  applyQuoteFonts(fonts) {
    if (this._quotesDisposed) return
    this.setData({ quoteFontStyle: `--quote-body-font:${fonts.banner};--quote-author-font:${fonts.body};--quote-banner-font:${fonts.banner};` })
    if (this._quoteCover && this._quoteCover.fontKey !== fonts.key) this._quoteCover = null
  },
  onShow() {
    this._quotesVisible = true
    this.prepareQuoteFonts()
    const pending = typeof getApp === 'function' && getApp().globalData.pendingQuoteId
    if (pending) {
      getApp().globalData.pendingQuoteId = ''
      const quote = quoteById(pending)
      this._pendingSharedQuoteId = quote ? '' : pending
      this.resetQuoteBatch(quote || initialQuote())
    }
    this.resolveSharedQuote()
    this.syncQuoteLibrary(false)
    const menu = this.getTabBar && this.getTabBar(); if (menu) menu.setData({ selected: 1, hide: false })
  },
  onResize() { this.setData({ pageLayoutStyle: contentStyle() }) },
  onQuoteAdVisibility(event) {
    this.setData({ quoteAdVisible: Boolean(this.data.quoteAdsEnabled && event && event.detail && event.detail.visible) })
  },
  resetQuoteBatch(first = null) {
    const quoteBatch = createQuoteBatch({ first, excludeIds: this.data.quoteBatch.map(row => row.id) })
    this._quoteIntent++
    this.setData({ quoteBatch, quoteIndex: 0, quote: quoteBatch[0] || null })
    this.ensureQuoteCover().catch(() => {})
  },
  resolveSharedQuote() {
    if (!this._quotesVisible || this.data.savingQuote) return
    const quote = this._pendingSharedQuoteId && quoteById(this._pendingSharedQuoteId)
    if (quote) { this._pendingSharedQuoteId = ''; this.resetQuoteBatch(quote) }
  },
  updateQuoteLibrary(result) {
    if (this._quotesDisposed || !result) return
    this.setData({ libraryVersion: result.library.version, libraryCount: result.library.total })
    this.prepareQuoteFonts()
    this.resolveSharedQuote()
  },
  syncQuoteLibrary() {
    if (this._quotesDisposed) return Promise.resolve()
    if (this._syncLibraryTask) return this._syncLibraryTask
    if (!shouldSyncLibrary()) return Promise.resolve()
    this.setData({ syncingLibrary: true })
    const run = syncLibrary({ force: false }).then(result => this.updateQuoteLibrary(result)).catch(() => {}).finally(() => {
      if (this._syncLibraryTask === run) this._syncLibraryTask = null
      if (!this._quotesDisposed) this.setData({ syncingLibrary: false })
    })
    this._syncLibraryTask = run
    return run
  },
  refreshQuotes() {
    if (this._quotesDisposed || !this._quotesVisible || this.data.savingQuote) return Promise.resolve()
    if (this._refreshQuotesTask) return this._refreshQuotesTask
    this._pendingSharedQuoteId = ''
    const activity = this._quoteActivity
    this.setData({ refreshingQuotes: true })
    const run = Promise.resolve().then(() => syncLibrary({ force: true })).then(result => {
      this.updateQuoteLibrary(result)
    }).catch(() => {}).then(() => {
      if (this._quotesDisposed || !this._quotesVisible || activity !== this._quoteActivity) return
      this.resetQuoteBatch()
    }).finally(() => {
      if (this._refreshQuotesTask === run) {
        this._refreshQuotesTask = null
        if (!this._quotesDisposed) this.setData({ refreshingQuotes: false })
      }
    })
    this._refreshQuotesTask = run
    return run
  },
  onQuoteChange(event) {
    const index = Number(event.detail && event.detail.current)
    if (!Number.isInteger(index) || index < 0 || index >= this.data.quoteBatch.length || index === this.data.quoteIndex) return
    this._quoteIntent++
    this._pendingSharedQuoteId = ''
    this.setData({ quoteIndex: index, quote: this.data.quoteBatch[index] })
    this.ensureQuoteCover().catch(() => {})
  },
  onQuoteTouchStart(event) {
    const touch = event.touches && event.touches[0]
    this._quoteSwipe = touch ? { x: touch.clientX, y: touch.clientY, index: this.data.quoteIndex } : null
  },
  onQuoteTouchEnd(event) {
    const start = this._quoteSwipe, touch = event.changedTouches && event.changedTouches[0]
    this._quoteSwipe = null
    if (!start || !touch || this.data.refreshingQuotes || !this._quotesVisible) return
    const x = touch.clientX - start.x, y = touch.clientY - start.y
    if (start.index === this.data.quoteBatch.length - 1 && x < -40 && Math.abs(x) > Math.abs(y) * 1.4
        && (!this._quoteEndNotice || Date.now() - this._quoteEndNotice > 1200)) {
      this._quoteEndNotice = Date.now()
      wx.showToast({ title: '下拉获取更多语录', icon: 'none', duration: 1500 })
    }
  },
  onQuoteTouchCancel() { this._quoteSwipe = null },
  ensureQuoteCover(quote = this.data.quote) {
    if (!quote || this._quotesDisposed) return Promise.reject(new Error('语录已关闭'))
    if (this._quoteCover && this._quoteCover.id === quote.id && this._quoteCover.fontKey === currentQuoteFonts().key) return Promise.resolve(this._quoteCover)
    if (this._quoteCoverTask) {
      if (this._quoteCoverTask.id === quote.id) return this._quoteCoverTask.promise
      return this._quoteCoverTask.promise.catch(() => {}).then(() => {
        if (this._quotesDisposed || (this.data.quote || {}).id !== quote.id) throw Error('语录已切换')
        return this.ensureQuoteCover(quote)
      })
    }
    const task = { id: quote.id }
    task.promise = renderQuoteImage(this, quote, true).then(image => {
      const cover = { id: quote.id, path: image.path, fontKey: image.fontKey || currentQuoteFonts().key }
      if (!this._quotesDisposed && (this.data.quote || {}).id === quote.id) this._quoteCover = cover
      return cover
    }).finally(() => { if (this._quoteCoverTask === task) this._quoteCoverTask = null })
    this._quoteCoverTask = task
    return task.promise
  },
  onShareAppMessage() {
    const quote = this.data.quote
    // An empty custom title leaves any native WeChat fallback to the platform.
    if (!quote) return { title: '', path: '/pages/quotes/index' }
    const data = { title: '', path: '/pages/quotes/index?from=quote_share&quote_id=' + quote.id }
    if (this._quoteCover && this._quoteCover.id === quote.id && this._quoteCover.fontKey === currentQuoteFonts().key) return { ...data, imageUrl: this._quoteCover.path }
    return { ...data, promise: this.ensureQuoteCover(quote).then(image => ({ ...data, imageUrl: image.path })).catch(() => data) }
  },
  async saveQuoteImage() {
    if (this.data.savingQuote || this.data.refreshingQuotes || !this.data.quote) return
    const quote = this.data.quote, intent = this._quoteIntent
    const isCurrent = () => !this._quotesDisposed && this._quotesVisible && this._quoteIntent === intent && (this.data.quote || {}).id === quote.id
    this.setData({ savingQuote: true })
    try {
      const image = await renderQuoteImage(this, quote, false)
      if (!isCurrent()) return
      await saveImageToAlbum(image.path)
      if (isCurrent()) wx.showToast({ title: '已保存到相册', icon: 'success' })
    } catch (error) { if (isCurrent()) wx.showToast({ title: error.message || '图片保存失败，请重试', icon: 'none' }) }
    finally { if (!this._quotesDisposed) this.setData({ savingQuote: false }) }
  },
  onHide() {
    this._quotesVisible = false; this._quoteIntent++; this._quoteActivity++
    this._refreshQuotesTask = null; this._quoteSwipe = null
    this.setData({ refreshingQuotes: false })
  },
  onUnload() { this._quotesDisposed = true; this._quoteIntent++; this._quoteActivity++ }
}))
