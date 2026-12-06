// 小程序启动文件：初始化微信云托管，不收集用户身份信息。
const CLOUD_ENV = 'prod-d1g25zvvkd79d524b'
const releaseInfo = require('./release-info')
const { STOCK_PAGE, parseShareEntry } = require('./utils/share-entry')
const { createLaunchAd } = require('./utils/launch-ad')
const { request } = require('./utils/request')
// 本地开发默认复用既有云端数据。仅启动隔离后端联调时显式设为true，
// 并将devApiBaseUrl设为环回地址；本地开发不等于必须运行本地后端。
const LOCAL_DEVELOPMENT_ONLY = false

App({
  onShow(options = {}) {
    // onLoad does not run again when a shared link returns to an already-open tab.
    // Timeline shares keep the current page path; both shared controller routes
    // must reset a warm entry to the same empty/default calculation state.
    const route = String(options.path || '').replace(/^\//, '')
    if (!this._launchEntrySeen) {
      this._launchEntrySeen = true
      this._launchEntryPath = route || 'pages/stock/index'
    }
    if (route === 'pages/quotes/index' && options.query && options.query.from === 'quote_share'
        && /^[a-f0-9]{16}$/.test(String(options.query.quote_id || ''))) this.globalData.pendingQuoteId = options.query.quote_id
    const stock = [STOCK_PAGE, 'pages/stock/index', 'pages/rules/index', 'pages/quotes/index', 'pages/my/index'].includes(route) ? parseShareEntry(options.query) : null
    if (stock) {
      this._launchFromShare = true
      this.globalData.pendingStock = stock
    }
  },
  onLaunch() {
    require('./utils/open-pdf').cleanupPdfFiles()
    this._launchAd = createLaunchAd({ version: releaseInfo.miniProgramVersion,
      fetchConfig: () => request({ url: '/api/launch-ad-config', timeout: 1500, retry: 0 }).then(result => result.data) })
    let envVersion = ''
    try {
      envVersion = wx.getAccountInfoSync().miniProgram.envVersion || ''
    } catch (error) {
      // 旧版基础库没有 getAccountInfoSync 时，按生产环境处理。
    }
    // 开发者工具走 devApiBaseUrl，跳过云托管初始化，避免云环境探测阻塞 appLaunch。
    if (wx.cloud && envVersion !== 'develop' && !LOCAL_DEVELOPMENT_ONLY) {
      wx.cloud.init({
        env: CLOUD_ENV,
        traceUser: false
      })
    }
  },
  onHide() { if (this._launchAd) this._launchAd.background() },
  loadQuoteFontFace(options) {
    // Global/native fonts are registered from App, lazily when Quotes needs them.
    wx.loadFontFace({ ...options, global: true, scopes: ['webview', 'native'], desc: { style: 'normal', weight: '400' } })
  },
  tryLaunchAd(page) {
    if (!this._launchAd || this._launchFromShare || this._launchEntryPath !== 'pages/stock/index') return
    const navigationVersion = page._launchAdNavigationVersion || 0
    // Only the first visible Home may offer the cold-start ad. Sharing and
    // navigation continue normally while its independent configuration loads.
    return this._launchAd.tryShow(() => !this._launchFromShare && !page.data.secondaryOpen
      && !page.data.searchFocused && !page.data.watchMenu
      && navigationVersion === (page._launchAdNavigationVersion || 0)
      && getCurrentPages().slice(-1)[0] === page)
  },
  globalData: {
    releaseInfo,
    localDevelopmentOnly: LOCAL_DEVELOPMENT_ONLY,
    // 生产环境通过 callContainer 访问云托管，不需要配置 request 合法域名。
    cloudEnv: CLOUD_ENV,
    cloudService: 'flask-9a5y',
    // 本地联调时可临时填写 http://127.0.0.1:8787；留空即使用云托管。
    apiBaseUrl: '',
    // 沿用冻结版：开发者工具读取原云服务；体验/正式环境使用callContainer。
    devApiBaseUrl: 'https://flask-9a5y-319926-10-1496305218.sh.run.tcloudbase.com',
    lastStock: null,
    pendingStock: null,
    pendingQuoteId: '',
    lastPredictionRefresh: null
  }
})
