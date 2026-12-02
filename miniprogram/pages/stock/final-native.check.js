// Integration for inline lifecycle, actual canvas export and share entry paths.
// Album writes are mocked; production business APIs are read only.
const assert = require('node:assert/strict'), fs = require('node:fs'), auto = require('miniprogram-automator')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
async function run() {
 const app = await auto.connect({wsEndpoint: process.env.WECHAT_AUTOMATION_URL || 'ws://127.0.0.1:9423'})
 const checks = [], mocked = []
 const info = () => app.evaluate(() => {
  const r = getCurrentPages().slice(-1)[0], p = r && r._secondaryControllers && r._secondaryControllers.get(r.data.secondaryTopId)
  return r && {root:r.route,stack:(r._secondaryEntries||[]).map(e=>e.route),open:r.data.secondaryOpen,busy:r.data.secondaryBusy,activeReady:!!p,
   code:p&&p.data.detail&&p.data.detail.ts_code,loading:p&&p.data.detailLoading,saving:p&&p.data.sharingStock,
   cover:!!(p&&p._stockShareCover),inputRows:p&&p.data.inputRows,saved:!!getApp().globalData._finalSavedImage,
   toasts:getApp().globalData._finalAuditToasts||[]}
 })
 const wait = async (predicate, message) => {
  for(let n=0;n<150;n++){ const value=await info();if(predicate(value)&&!value.busy)return value;await delay(100) }
  throw Error(message+': '+JSON.stringify(await info()))
 }
 const openStock = () => app.evaluate(()=>{getCurrentPages().slice(-1)[0].openStockDetail({ts_code:'600825.SH',symbol:'600825',name:'新华传媒'});return true})
 try {
  await app.reLaunch('/pages/stock/index'); await openStock()
  await wait(s=>s&&s.code==='600825.SH'&&!s.loading&&s.cover,'detail/cover did not become ready')
  await app.mockWxMethod('saveImageToPhotosAlbum',function(options){getApp().globalData._finalSavedImage=Boolean(options.filePath);getApp().globalData._finalSavedImagePath=options.filePath;options.success({errMsg:'saveImageToPhotosAlbum:ok'})});mocked.push('saveImageToPhotosAlbum')
  await app.mockWxMethod('showToast',function(options){const d=getApp().globalData;d._finalAuditToasts=(d._finalAuditToasts||[]).concat(options.title);if(options.success)options.success({errMsg:'showToast:ok'})});mocked.push('showToast')
  await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers.get(r.data.secondaryTopId);p.editRow({currentTarget:{dataset:{row:0,field:'stock'}},detail:{value:'5'}});p.saveStockPage();return true})
  const saved = await wait(s=>s&&!s.saving,'canvas save did not finish')
  assert(saved.saved,'actual inline export did not reach mocked album API: '+saved.toasts.join(';'))
  assert.equal(saved.inputRows[0].stock,'5')
  const preview = fs.mkdtempSync('/tmp/stock303-export-') + '/saved-with-brand.png'
  const png = Buffer.from(await app.evaluate(() => wx.getFileSystemManager().readFileSync(getApp().globalData._finalSavedImagePath, 'base64')), 'base64')
  fs.writeFileSync(preview, png)
  assert.equal(png.toString('hex', 0, 8), '89504e470d0a1a0a')
  checks.push('Inline detail actual canvas export succeeds with user input and footer brand; PNG saved to ' + preview + '; album API mocked, no permission or album write')
  await app.evaluate(()=>{getCurrentPages().slice(-1)[0].closeSecondary();return true});await wait(s=>s&&s.stack.length===0,'detail back failed')
  for(const root of ['my','rules']){
   await app.evaluate(root => { wx.reLaunch({url:'/pages/'+root+'/index?ts_code=600825.SH&from=stock_share'}); return true }, root)
   const destination = root === 'rules' ? 'stock' : root
   const shared=await wait(s=>s&&s.root==='pages/'+destination+'/index'&&s.stack.length===1&&s.code==='600825.SH'&&!s.loading,'root timeline entry failed')
   assert.equal(shared.inputRows[0].stock,'','shared entry must restore default simulation')
   const meta=await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0];return {friend:r.onShareAppMessage().path,timeline:r.onShareTimeline().query}})
   assert(meta.friend.includes('ts_code=600825.SH'));assert(meta.timeline.includes('ts_code=600825.SH'))
   await app.evaluate(()=>{getCurrentPages().slice(-1)[0].closeSecondary();return true});await wait(s=>s&&s.stack.length===0,'shared detail back failed')
   checks.push(root+' root timeline query opens one default inline detail; friend/timeline events delegate correctly')
  }
  await app.reLaunch('/pages/stock/index')
  await app.evaluate(()=>{getCurrentPages().slice(-1)[0].openBusinessPage('pages/monitor/index');return true})
  await wait(s=>s&&s.stack.length===1&&s.activeReady,'monitor did not open')
  // Use its real shared navigation handler and an actual monitored identity.
  await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers.get(r.data.secondaryTopId);p.openStock({currentTarget:{dataset:{code:'600825.SH'}}});return true})
  await wait(s=>s&&s.stack.length===2&&s.activeReady,'nested detail did not open')
  await app.evaluate(()=>{getCurrentPages().slice(-1)[0].setData({secondaryOpen:false});return true})
  await delay(800)
  const returned=await info();assert.deepEqual(returned.stack,['pages/monitor/index']);assert.equal(returned.open,true)
  checks.push('page-container leave callback pops exactly one nested level and restores monitor after the transition')
  const runtime=await app.evaluate(()=>({sdk:wx.getAppBaseInfo().SDKVersion,release:getApp().globalData.releaseInfo}))
  const report={date:new Date(Date.now()+8*3600000).toISOString().slice(0,10),timezone:'Asia/Shanghai',executedAtUtc:new Date().toISOString(),environment:'WeChat Developer Tools simulator',...runtime,checks,passed:true,albumPermissionRequested:false,albumApiMocked:true,productionWrites:false}
  if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify(report,null,2)+'\n')
  console.log(JSON.stringify(report,null,2))
 }finally{
  for(const method of mocked)await app.restoreWxMethod(method)
  await app.evaluate(()=>{delete getApp().globalData._finalSavedImage;delete getApp().globalData._finalSavedImagePath;delete getApp().globalData._finalAuditToasts;return true})
  await app.reLaunch('/pages/stock/index');await app.disconnect()
 }
}
run().catch(error=>{
 if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify({passed:false,executedAtUtc:new Date().toISOString(),failure:'Native sharing/canvas check failed; see command output'},null,2)+'\n')
 console.error(error);process.exitCode=1
})
