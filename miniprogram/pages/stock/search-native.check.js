// Native simulator read-only search and dismissal regression; no watchlist/production writes.
const assert = require('node:assert/strict'), fs = require('node:fs'), auto = require('miniprogram-automator')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
async function run() {
 const app = await auto.connect({wsEndpoint: process.env.WECHAT_AUTOMATION_URL || 'ws://127.0.0.1:9423'})
 try {
  await app.reLaunch('/pages/stock/index'); await delay(350); app.pageMap.clear(); const page = await app.currentPage()
  const input = await page.$('.search-input')
  const inputCases = []
  const type = async value => {
    if (!await page.data('searchFocused')) await input.tap()
    await input.input(value)
    await delay(80)
    const nativeValue = await input.value(), modelValue = await page.data('query')
    assert.equal(nativeValue, value, 'native input must retain the typed value')
    assert.equal(modelValue, value, 'model cannot turn an empty composition into undefined')
    inputCases.push({ typed: value, nativeValue, modelValue })
  }
  const expectCode = async code => {
    for (let n = 0; n < 120; n++) {
      if ((await page.data('suggestions')).some(stock => stock.ts_code === code)) return
      await delay(100)
    }
    throw Error('No candidate for ' + code + ': query=' + await page.data('query') + ', error=' + await page.data('searchError'))
  }
  await input.tap()
  for (const value of ['xin', '新', '新华', '新', '']) await type(value)
  await delay(350); assert.equal(await page.$('.suggestions'), null)
  await type('新华传媒'); await expectCode('600825.SH')
  await (await page.$('.clear-icon')).tap(); await delay(120)
  assert.equal(await input.value(), ''); assert.equal(await page.data('query'), '')
  for (const value of ['zhen', '', '真', '', '真视通']) await type(value)
  await expectCode('002771.SZ')
  await type(''); await type('002771'); await expectCode('002771.SZ')
  await type(''); await type('zst'); await expectCode('002771.SZ')
  const count = (await page.$$('.suggestion')).length; assert(count > 0)
  const outside = await page.$('.watchlist-head') || await page.$('.guide-lines')
  await outside.tap(); await delay(180)
  assert.equal(await page.$('.suggestions'), null)
  assert.equal(await page.data('searchFocused'), false)
  assert.equal(await input.attribute('focus'), 'false', 'outside dismissal must release native focus as well as visual focus')
  assert.equal(await page.data('query'), 'zst', 'outside tap retains the typed query')
  // Refocus and select the real first candidate, using native element events.
  await input.tap(); await expectCode('002771.SZ')
  const code = (await page.data('suggestions'))[0].ts_code
  await (await page.$('.suggestion')).tap(); await delay(500)
  assert.equal(await page.$('.suggestions'), null)
  const top = (await page.data('secondaryViews')).at(-1)
  assert.equal(top.route, 'pages/detail/index'); assert.equal(top.options.ts_code, code)
  await page.callMethod('closeSecondary'); await delay(250)
  assert.equal(await page.$('.suggestions'), null, 'return cannot reopen the prior search popup')
  const report = {date:new Date(Date.now()+8*3600000).toISOString().slice(0,10),timezone:'Asia/Shanghai',executedAtUtc:new Date().toISOString(),environment:'WeChat Developer Tools simulator',release:require('../../release-info'),passed:true,
   checks:['Chinese/pinyin composition payloads, progressive deletion and empty native values','Chinese name, numeric code and pinyin search after deletion','clear button empties native and model value','live zst candidates','outside tap closes popup and retains query','refocus restores search','candidate tap opens the correct inline detail','return keeps popup closed'],inputCases,
   limitation:'simulator input payload sequences; physical mobile IME candidate selection requires user device verification',productionWrites:false,storageWrites:false}
  if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify(report,null,2)+'\n')
  console.log(JSON.stringify(report,null,2))
 } finally { await app.reLaunch('/pages/stock/index'); await app.disconnect() }
}
run().catch(error=>{
 if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify({passed:false,executedAtUtc:new Date().toISOString(),failure:'Native search check failed; see command output'},null,2)+'\n')
 console.error(error);process.exitCode=1
})
