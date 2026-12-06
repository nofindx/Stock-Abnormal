// OFL font subsets use the existing cloud transport, then a verified Data URL.
// No external-font domain, account permission or full font in the app package.
const { request, requestBinary } = require('./request')
const { sha256Bytes } = require('./sha256')
const CACHE_KEY = 'stockQuoteFonts.v1', DAY = 86400000
const FALLBACK = Object.freeze({ body: 'serif', banner: 'serif', key: 'system', ready: false })
function validateManifest(value) {
  if (!value || value.schemaVersion !== 1 || !/^\d+\.\d+\.\d+$/.test(value.contentVersion)
      || !value.fonts || Object.keys(value.fonts).sort().join(',') !== 'banner,body') throw Error('字体信息无效')
  if (!value.licenses || ['body', 'banner'].some(role => typeof value.licenses[role] !== 'string'
      || !value.licenses[role].includes('SIL OPEN FONT LICENSE Version 1.1') || value.licenses[role].length > 12000)) throw Error('字体许可缺失')
  for (const font of Object.values(value.fonts)) {
    if (!font || !/^[a-f0-9]{64}$/.test(font.sha256) || !Number.isInteger(font.byteLength)
        || font.byteLength < 1 || font.byteLength > 600 * 1024
        || font.path !== '/api/quotes/fonts/' + font.sha256 + '.woff') throw Error('字体信息无效')
  }
  if (Object.values(value.fonts).reduce((n, x) => n + x.byteLength, 0) > 650 * 1024) throw Error('字体信息过大')
  return value
}
function validateBytes(buffer, info) {
  if (!(buffer instanceof ArrayBuffer) || buffer.byteLength !== info.byteLength) throw Error('字体下载不完整')
  const bytes = new Uint8Array(buffer)
  if (String.fromCharCode(...bytes.slice(0, 4)) !== 'wOFF' || sha256Bytes(bytes) !== info.sha256) throw Error('字体校验失败')
  return buffer
}
function createFontClient({ storage, fetchManifest, fetchBytes, loadFace, encode, decode, now = Date.now }) {
  let state = FALLBACK, inflight = null, memory = null, failedUntil = 0
  const loaded = new Map()
  async function activate(manifest, files) {
    const next = { ready: true, key: Object.values(manifest.fonts).map(x => x.sha256).join(':') }
    for (const role of ['banner', 'body']) {
      const info = manifest.fonts[role], family = 'YuanziQuote' + role + '_' + info.sha256.slice(0, 16)
      if (!loaded.has(family)) {
        const promise = loadFace(family, 'url("data:font/woff;base64,' + files[role] + '")')
        loaded.set(family, promise)
        try { await promise } catch (error) { loaded.delete(family); throw error }
      } else await loaded.get(family)
      next[role] = family
    }
    state = next
    return state
  }
  function ensure(contentVersion = '') {
    if (inflight) return inflight
    if (memory && state.ready && memory.requestVersion === contentVersion
        && now() >= memory.checkedAt && now() - memory.checkedAt < DAY) return Promise.resolve(state)
    if (now() < failedUntil) return Promise.resolve(state)
    inflight = Promise.resolve().then(async () => {
      let saved = memory
      if (!saved) {
        try {
          const candidate = storage.get(CACHE_KEY)
          if (candidate) {
            validateManifest(candidate.manifest)
            for (const role of ['banner', 'body']) validateBytes(decode(candidate.files[role]), candidate.manifest.fonts[role])
            saved = candidate
          }
        } catch (_) { saved = null }
      }
      if (saved) {
        try {
          await activate(saved.manifest, saved.files)
          memory = saved
          if (saved.requestVersion === contentVersion && now() >= saved.checkedAt && now() - saved.checkedAt < DAY) return state
        } catch (_) { /* A native font failure does not block readable content. */ }
      }
      const manifest = validateManifest(await fetchManifest()), files = {}
      await Promise.all(['banner', 'body'].map(async role => {
        const info = manifest.fonts[role]
        if (saved && saved.manifest.fonts[role].sha256 === info.sha256) files[role] = saved.files[role]
        else files[role] = encode(validateBytes(await fetchBytes(info.path), info))
      }))
      await activate(manifest, files)
      memory = { manifest, files, checkedAt: now(), requestVersion: contentVersion }
      try { storage.set(CACHE_KEY, memory) } catch (_) { /* Font use remains valid for this session. */ }
      failedUntil = 0
      return state
    }).catch(() => { failedUntil = now() + 60000; return state }).finally(() => { inflight = null })
    return inflight
  }
  return { ensure, current: () => state }
}
let client
function ensureQuoteFonts(contentVersion = '', platform = typeof wx === 'undefined' ? null : wx) {
  if (!platform || typeof platform.loadFontFace !== 'function' || typeof platform.arrayBufferToBase64 !== 'function') return Promise.resolve(FALLBACK)
  if (!client) client = createFontClient({
    storage: { get: key => platform.getStorageSync(key), set: (key, value) => platform.setStorageSync(key, value) },
    fetchManifest: () => request({ url: '/api/quotes/fonts', timeout: 6000, retry: 0 }).then(r => r.data),
    fetchBytes: url => requestBinary({ url, timeout: 8000, retry: 0 }),
    encode: value => platform.arrayBufferToBase64(value), decode: value => platform.base64ToArrayBuffer(value),
    loadFace: (family, source) => new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error('字体加载超时')), 8000)
      const options = { family, source, global: true, scopes: ['webview', 'native'], desc: { style: 'normal', weight: '400' },
        success: value => { clearTimeout(timer); resolve(value) }, fail: error => { clearTimeout(timer); reject(error) } }
      const app = typeof getApp === 'function' && getApp()
      if (app && typeof app.loadQuoteFontFace === 'function') app.loadQuoteFontFace(options)
      else platform.loadFontFace(options)
    })
  })
  return client.ensure(contentVersion)
}
function currentQuoteFonts() { return client ? client.current() : FALLBACK }
module.exports = { ensureQuoteFonts, currentQuoteFonts, createFontClient, validateManifest, validateBytes, FALLBACK, CACHE_KEY }
