const assert = require('node:assert/strict'), crypto = require('node:crypto'), fs = require('node:fs'), path = require('node:path')
const { createFontClient, validateManifest, validateBytes, fontStorage, CACHE_KEY } = require('./quote-fonts')
const { sha256Bytes } = require('./sha256')
const root = path.join(__dirname, '../../server/content/quote-fonts')
const original = JSON.parse(fs.readFileSync(path.join(root, 'manifest.json')))
const bytes = info => Uint8Array.from(fs.readFileSync(path.join(root, info.sha256 + '.woff'))).buffer
async function run() {
  for (const n of [0, 1, 55, 56, 63, 64, 65, 450716]) {
    const input = crypto.randomBytes(n)
    assert.equal(sha256Bytes(input), crypto.createHash('sha256').update(input).digest('hex'))
  }
  assert.equal(validateManifest(original), original)
  const stored = new Map(), adapter = fontStorage({
    getStorageSync: key => stored.get(key),
    setStorageSync(key, value) {
      assert(Buffer.byteLength(JSON.stringify(value)) < 1024 * 1024, 'each font cache key remains below WeChat 1 MiB limit')
      stored.set(key, value)
    }, removeStorageSync: key => stored.delete(key)
  })
  const files = Object.fromEntries(Object.entries(original.fonts).map(([role, info]) => [role, Buffer.from(bytes(info)).toString('base64')]))
  adapter.set(CACHE_KEY, { manifest: original, files, checkedAt: 1, requestVersion: 'current' })
  assert.equal(stored.size, 1)
  assert.deepEqual(adapter.get(CACHE_KEY).files, files)
  for (const mutate of [m => { delete m.fontSet }, m => { delete m.licenses }, m => { m.fonts.body.path = 'https://external/font.woff' },
    m => { m.fonts.body.byteLength = 9999999 }, m => { m.fonts.body.sha256 = 'bad' }]) {
    const invalid = JSON.parse(JSON.stringify(original)); mutate(invalid); assert.throws(() => validateManifest(invalid))
  }
  for (const info of Object.values(original.fonts)) {
    assert.equal(validateBytes(bytes(info), info).byteLength, info.byteLength)
    const broken = bytes(info); new Uint8Array(broken)[100] ^= 1
    assert.throws(() => validateBytes(broken, info), /校验失败/)
    assert.throws(() => validateBytes(new ArrayBuffer(1), info), /不完整/)
  }
  let clock = 1000, manifest = original, requests = [], loads = [], cache = new Map(), offline = false, nativeFail = false, diskFull = false
  const create = () => createFontClient({
    now: () => clock,
    storage: { get: k => cache.get(k), set(k, v) { assert.equal(k, CACHE_KEY); if (diskFull) throw Error('disk full'); cache.set(k, v) } },
    fetchManifest: async () => { requests.push('manifest'); if (offline) throw Error('offline'); return manifest },
    fetchBytes: async url => { requests.push(url); return bytes(Object.values(manifest.fonts).find(x => x.path === url)) },
    encode: b => Buffer.from(b).toString('base64'), decode: s => Uint8Array.from(Buffer.from(s, 'base64')).buffer,
    loadFace: async (family, source) => { loads.push(family); assert(source.startsWith('url("data:font/woff;base64,')); if (nativeFail) throw Error('native failure') }
  })
  const client = create(), first = client.ensure('1.1.0')
  assert.equal(first, client.ensure('1.1.0'), 'concurrent calls coalesce')
  const ready = await first
  assert(ready.ready); assert.notEqual(ready.banner, ready.body); assert.equal(requests.length, 3); assert.equal(loads.length, 2)
  await client.ensure('1.1.0'); assert.equal(requests.length, 3); assert.equal(loads.length, 2)
  await create().ensure('1.1.0'); assert.equal(requests.length, 3, 'cold cached startup never downloads')
  const future = create()
  assert.equal((await future.ensure('9.0.0')).ready, false, 'old server/cache font metadata cannot cover a newer content seed')
  requests.length = 3
  clock += 86400000
  await client.ensure('1.1.0'); assert.equal(requests.length, 4, '24h only checks manifest when hashes match')
  manifest = { ...original, contentVersion: '1.2.0' }
  await client.ensure('1.2.0'); assert.equal(requests.length, 5, 'content version prompts check without duplicating same fonts')
  offline = true; clock += 86400000
  assert((await client.ensure('1.2.0')).ready, 'last known good font survives network failure')
  const failedCalls = requests.length; await client.ensure('1.2.0'); assert.equal(requests.length, failedCalls, 'failure backs off')
  cache = new Map(); const fresh = create()
  assert.equal((await fresh.ensure('1.2.0')).ready, false, 'offline cold open remains readable with system font')
  offline = false; clock += 60001; nativeFail = true
  assert.equal((await fresh.ensure('1.2.0')).ready, false)
  nativeFail = false; diskFull = true; clock += 60001
  assert((await fresh.ensure('1.2.0')).ready, 'native failure is retryable and disk-full still allows this session')
  diskFull = false; await create().ensure('1.1.0')
  cache.get(CACHE_KEY).files.body = 'Y29ycnVwdA=='
  const beforeRepair = requests.length
  assert((await create().ensure('1.1.0')).ready); assert.equal(requests.length - beforeRepair, 3, 'corrupt cache is repaired completely')
  // A published subset change must register a different family and invalidate covers.
  const alternate = JSON.parse(JSON.stringify(original)); alternate.fonts.body = alternate.fonts.banner
  alternate.contentVersion = '1.2.0'
  manifest = alternate; clock += 86400000
  const changed = await client.ensure('1.2.0')
  assert(changed.ready); assert.notEqual(changed.key, ready.key); assert.notEqual(changed.body, ready.body)
  console.log('quote fonts passed: binary SHA, OFL, content checks, cloud paths, single flight, verified cold cache, 24h/version checks, offline/native/disk failure, retry and changed-family activation')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
