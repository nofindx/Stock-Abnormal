const assert = require('node:assert/strict')
let pdf = require('./open-pdf')
const { requestBinary } = require('./request')
let env = 'trial', mode = 'ok', call = null, downloads = 0, opens = 0, hidden = 0, clock = Date.now()
const nativeNow = Date.now
Date.now = () => clock
const files = new Map(), removed = []
const app = { globalData: { cloudEnv: 'test-env', cloudService: 'test-service', devApiBaseUrl: 'https://test.example' } }
global.getApp = () => app
const bytes = Uint8Array.from(Buffer.from('%PDF-1.7 binary document')).buffer
function success(o) {
  call = o
  assert.equal(o.responseType, 'arraybuffer'); assert.equal(o.dataType, 'other')
  if (mode === 'network') return o.fail({ errMsg: 'unavailable' })
  o.success({ statusCode: mode === 'http' ? 404 : 200, data: mode === 'body' ? new ArrayBuffer(8) : bytes })
}
const fs = {
  writeFile(o) { assert.equal(o.data, bytes); if (mode === 'disk') { o.fail(Error('disk full')); return }; files.set(o.filePath, o.data); o.success() },
  readdir(o) { o.success({ files: [...files.keys()].map(path => path.slice('/user/'.length)) }) },
  unlink(o) { removed.push(o.filePath); files.delete(o.filePath) }
}
let readingPath = ''
global.wx = {
  env: { USER_DATA_PATH: '/user' }, getAccountInfoSync: () => ({ miniProgram: { envVersion: env } }),
  cloud: { callContainer: success }, request: success, downloadFile() { downloads++ },
  showLoading() {}, hideLoading() { hidden++ }, getFileSystemManager: () => fs,
  openDocument(o) { opens++; readingPath = o.filePath; assert(files.has(readingPath)); assert.equal(o.fileType, 'pdf'); assert.equal(o.showMenu, true); mode === 'viewer' ? o.fail(Error('viewer')) : o.success() }
}
async function run() {
  const url = 'https://old-public.example/api/monitor/announcement?token=signed'
  await pdf.openPdf(url)
  assert.equal(call.path, '/api/monitor/announcement?token=signed')
  assert.deepEqual(call.config, { env: 'test-env' }); assert.equal(call.header['X-WX-SERVICE'], 'test-service')
  assert.equal(opens, 1); assert.equal(downloads, 0)
  assert(files.has(readingPath), 'openDocument success is reader-open, not reader-close; its file must still exist')
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(files.get(readingPath), bytes, 'the native viewer can read asynchronously after success')
  const firstPath = readingPath
  assert(app.globalData.requestPerformance.every(x => !JSON.stringify(x).includes('signed')))
  env = 'develop'; await pdf.openPdf(url)
  assert.equal(call.url, 'https://test.example/api/monitor/announcement?token=signed')
  assert.equal(call.timeout, 30000); assert(files.has(firstPath), 'opening another document retains earlier native reader files')
  app.globalData.localDevelopmentOnly = true; app.globalData.devApiBaseUrl = 'http://127.0.0.1:8787'
  await pdf.openPdf(url); assert(call.url.startsWith('http://127.0.0.1:8787/'))
  app.globalData.localDevelopmentOnly = false; env = 'trial'
  const retained = [...files.keys()]
  for (const failure of ['network', 'http', 'body', 'disk', 'viewer']) {
    mode = failure; const before = opens; let errors = 0
    await assert.rejects(pdf.openPdf(url, { onError() { errors++ } }))
    assert.equal(errors, 1); if (failure !== 'viewer') assert.equal(opens, before)
    assert.deepEqual([...files.keys()], retained, 'failed downloads/viewers leave no new file and do not remove existing reader files')
  }
  mode = 'ok'
  for (const cancelCheckpoint of [1, 2, 3]) {
    let checkpoint = 0
    const beforeCancel = opens
    await assert.rejects(pdf.openPdf(url, { isCurrent: () => ++checkpoint !== cancelCheckpoint }), error => error.code === 'DOCUMENT_OPEN_CANCELLED')
    assert.equal(opens, beforeCancel, 'cancel before download/after download/after write cannot open the reader')
    assert.deepEqual([...files.keys()], retained, 'cancel cleans only its unopened file')
  }
  const before = opens
  await assert.rejects(pdf.openPdf('https://untrusted.example/not-the-proxy?token=x'))
  assert.equal(opens, before)
  assert.equal(await requestBinary({ url: '/api/monitor/announcement?token=signed', retry: 0 }), bytes)
  clock += 25 * 60 * 60 * 1000
  files.set('/user/unrelated.pdf', bytes)
  files.set('/user/announcement-not-a-timestamp.pdf', bytes)
  pdf.cleanupPdfFiles()
  assert(files.has(firstPath), 'cleanup never invalidates a reader file from this live session even after24h')
  // A new module instance models a cold launch; only owned expired files go.
  delete require.cache[require.resolve('./open-pdf')]; pdf = require('./open-pdf')
  const recent = `/user/announcement-${clock - 1000}-9.pdf`; files.set(recent, bytes)
  pdf.cleanupPdfFiles()
  assert(!files.has(firstPath)); assert(files.has(recent)); assert(files.has('/user/unrelated.pdf')); assert(files.has('/user/announcement-not-a-timestamp.pdf'))
  assert(hidden >= 8)
  console.log('PDF tests passed: cloud binary, native reader retains file after success, deferred expiry cleanup, error cleanup and local routing')
}
run().catch(error => { console.error(error); process.exitCode = 1 }).finally(() => { Date.now = nativeNow })
