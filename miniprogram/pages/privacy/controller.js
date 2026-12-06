function createPrivacyPage() { return {
  data: { documentMode: 'all', showBusinessEntries: false, hideToolDisclaimer: true },
  onLoad(options = {}) {
    const documentMode = ['privacy', 'user'].includes(options.kind) ? options.kind : 'all'
    this.setData({ documentMode })
    if (!this._inlineComponent) wx.setNavigationBarTitle({ title: documentMode === 'privacy' ? '隐私协议' : documentMode === 'user' ? '用户协议' : '隐私与用户协议' })
  }
} }
module.exports = { createPrivacyPage }
