const assert = require('assert')
const fs = require('fs')
const path = require('path')
const vm = require('vm')

// 微信运行时不像 Node 一样支持 require(JSON)。使用仅支持 JS 的加载器，
// 从真实 app.js 执行启动，避免打包成功掩盖 App 尚未注册的错误。
function boot(envVersion) {
  const root = __dirname
  let definition
  let activePages = []
  const cloudCalls = []
  const cache = new Map()
  const context = vm.createContext({
    App(value) { definition = value },
    getCurrentPages: () => activePages,
    wx: {
      getAccountInfoSync: () => ({ miniProgram: { envVersion } }),
      cloud: { init: value => cloudCalls.push(value) }
    }
  })
  function load(file) {
    if (cache.has(file)) return cache.get(file).exports
    const module = { exports: {} }
    cache.set(file, module)
    const source = fs.readFileSync(file, 'utf8')
    const execute = vm.runInContext(`(function(require, module, exports) {\n${source}\n})`, context, { filename: file })
    execute(request => {
      assert(request.startsWith('.'), 'App dependencies must be local modules')
      assert(!path.extname(request) || path.extname(request) === '.js', `Unsupported mini-program module: ${request}`)
      return load(path.resolve(path.dirname(file), `${request}${path.extname(request) ? '' : '.js'}`))
    }, module, module.exports)
    return module.exports
  }
  load(path.join(root, 'app.js'))
  assert(definition, 'App must register before pages can start')
  definition.onLaunch()
  assert.deepStrictEqual(JSON.parse(JSON.stringify(definition.globalData.releaseInfo)), JSON.parse(fs.readFileSync(path.join(root, 'release-info.json'), 'utf8')))
  assert.strictEqual(definition.globalData.cloudService, 'flask-9a5y')
  assert.strictEqual(definition.globalData.devApiBaseUrl, 'https://flask-9a5y-319926-10-1496305218.sh.run.tcloudbase.com')
  assert.strictEqual(definition.globalData.localDevelopmentOnly, false)
  assert.strictEqual(cloudCalls.length, envVersion === 'develop' ? 0 : 1,
    'developer tools use the existing HTTPS source; trial/release retain cloud initialization')
  if (cloudCalls.length) assert.strictEqual(cloudCalls[0].traceUser, false)
  definition.onShow({ path: 'pages/quotes/index', query: { from: 'quote_share', quote_id: '0123456789abcdef', text: 'untrusted' } })
  assert.strictEqual(definition.globalData.pendingQuoteId, '0123456789abcdef')
  assert.strictEqual(definition.globalData.pendingStock, null)
  definition.globalData.pendingQuoteId = ''
  definition.onShow({ path: 'pages/quotes/index', query: { from: 'quote_share', quote_id: '../bad' } })
  assert.strictEqual(definition.globalData.pendingQuoteId, '')
  delete definition._launchEntrySeen
  const launch = definition._launchAd
  const home = { data: { secondaryOpen: false, searchFocused: false, watchMenu: null } }
  let valid
  definition._launchAd = { tryShow(check) { valid = check; return Promise.resolve('disabled') } }
  activePages = [home]
  definition.onShow({ path: 'pages/stock/index', query: {} })
  definition.tryLaunchAd(home)
  assert.strictEqual(valid(), true)
  home._launchAdNavigationVersion = 1
  assert.strictEqual(valid(), false, 'navigation or search before config arrives permanently invalidates that launch')
  definition.tryLaunchAd(home)
  assert.strictEqual(valid(), true)
  home.data.searchFocused = true
  assert.strictEqual(valid(), false)
  home.data.searchFocused = false
  activePages = []
  assert.strictEqual(valid(), false)
  definition._launchAd = launch
  definition.onShow({ path: 'pages/stock/index', query: { from: 'stock_share', ts_code: '301313.SZ', inputRows: 'never copy' } })
  assert.strictEqual(definition.globalData.pendingStock.ts_code, '301313.SZ')
  assert.strictEqual(definition.globalData.pendingStock.fromShare, true)
  assert.strictEqual(definition.globalData.pendingStock.inputRows, undefined)
  definition.globalData.pendingStock = null
  definition.onShow({ path: 'pages/detail/index', query: { from: 'stock_share', ts_code: '600825.SH', stock: 'do not copy' } })
  assert.strictEqual(definition.globalData.pendingStock.ts_code, '600825.SH', 'warm timeline entry also resets a native detail route')
  assert.strictEqual(definition.globalData.pendingStock.stock, undefined)
  definition.globalData.pendingStock = null
  definition.onShow({ path: 'pages/stock/index', query: { ts_code: '301313.SZ' } })
  assert.strictEqual(definition.globalData.pendingStock, null, 'ordinary foreground must not initialize shared state')
  definition.onShow({ path: 'pages/stock/index', query: { from: 'stock_share', ts_code: '../invalid' } })
  assert.strictEqual(definition.globalData.pendingStock, null)
}

boot('develop')
boot('trial')
boot('release')
console.log('mini-program JS-only App startup tests passed (develop/trial/release)')
