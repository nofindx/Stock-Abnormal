const assert = require('node:assert/strict')
const { openPdf } = require('./open-pdf')
const { requestBinary } = require('./request')
let env = 'trial', mode = 'ok', call = null, downloads = 0, opens = 0, writes = [], removed = [], hidden = 0
const app = { globalData: { cloudEnv: 'test-env', cloudService: 'test-service', devApiBaseUrl: 'https://test.example' } }
global.getApp = () => app
const bytes = Uint8Array.from(Buffer.from('%PDF-1.7 binary document')).buffer
function success(o) {
  call = o
  assert.equal(o.responseType, 'arraybuffer'); assert.equal(o.dataType, 'other')
  if (mode === 'network') return o.fail({ errMsg: 'unavailable' })
  o.success({ statusCode: mode === 'http' ? 404 : 200, data: mode === 'body' ? new ArrayBuffer(8) : bytes })
}
global.wx = {
  env: { USER_DATA_PATH: '/user' }, getAccountInfoSync: () => ({ miniProgram: { envVersion: env } }),
  cloud: { callContainer: success }, request: success, downloadFile() { downloads++ },
  showLoading() {}, hideLoading() { hidden++ },
  getFileSystemManager: () => ({ writeFile(o) { writes.push(o.filePath); assert.equal(o.data, bytes); mode === 'disk' ? o.fail(Error('disk full')) : o.success() },
    unlink(o) { removed.push(o.filePath) } }),
  openDocument(o) { opens++; assert.equal(o.fileType, 'pdf'); assert.equal(o.showMenu, true); mode === 'viewer' ? o.fail(Error('viewer')) : o.success() }
}
async function run() {
  const url = 'https://old-public.example/api/monitor/announcement?token=signed'
  await openPdf(url)
  assert.equal(call.path, '/api/monitor/announcement?token=signed')
  assert.deepEqual(call.config, { env: 'test-env' }); assert.equal(call.header['X-WX-SERVICE'], 'test-service')
  assert.equal(opens, 1); assert.deepEqual(writes, removed); assert.equal(downloads, 0)
  assert(app.globalData.requestPerformance.every(x => !JSON.stringify(x).includes('signed')))
  env = 'develop'; await openPdf(url)
  assert.equal(call.url, 'https://test.example/api/monitor/announcement?token=signed')
  assert.equal(call.timeout, 30000); assert.deepEqual(writes, removed)
  app.globalData.localDevelopmentOnly = true; app.globalData.devApiBaseUrl = 'http://127.0.0.1:8787'
  await openPdf(url); assert(call.url.startsWith('http://127.0.0.1:8787/'))
  app.globalData.localDevelopmentOnly = false; env = 'trial'
  for (const failure of ['network', 'http', 'body', 'disk', 'viewer']) {
    mode = failure; const before = opens; let errors = 0
    await assert.rejects(openPdf(url, { onError() { errors++ } }))
    assert.equal(errors, 1); if (failure !== 'viewer') assert.equal(opens, before)
    assert.deepEqual(writes, removed, 'no temporary document survives success or failure')
  }
  mode = 'ok'; const before = opens
  await assert.rejects(openPdf('https://untrusted.example/not-the-proxy?token=x'))
  assert.equal(opens, before)
  assert.equal(await requestBinary({ url: '/api/monitor/announcement?token=signed', retry: 0 }), bytes)
  assert(hidden >= 8)
  console.log('PDF transport tests passed: trial cloud binary, local routing, document validation, reader and file cleanup; no download-domain dependency')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
