// Real WeChat renderer navigation audit; one empty official Back interceptor. No production writes; preserve local stocks.
const assert = require('node:assert/strict'), fs = require('node:fs'), auto = require('miniprogram-automator')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
async function run() {
  const app = await auto.connect({ wsEndpoint: process.env.WECHAT_AUTOMATION_URL || 'ws://127.0.0.1:9423' })
  const checks = [], frames = []
  const state = () => app.evaluate(() => { const r = getCurrentPages().slice(-1)[0]; return {
    root:r.route, ready:Boolean(r._secondaryHostReady), routes:(r._secondaryEntries||[]).map(e=>e.route), ids:(r._secondaryEntries||[]).map(e=>e.id),
    views:(r.data.secondaryViews||[]).map(e=>({id:e.id,route:e.route})), top:r.data.secondaryTopId,
    busy:r.data.secondaryBusy, motion:r.data.secondaryMotion, mounted:r._secondaryControllers?r._secondaryControllers.size:0, epoch:r.data.secondaryBackEpoch, backOpen:r.data.secondaryBackOpen, nativeDepth:getCurrentPages().length } })
  const idle = async () => { for(let n=0;n<80;n++){const s=await state();if(s.ready && !s.busy && s.mounted===s.routes.length)return s;await delay(50)}throw Error('Navigation did not settle: '+JSON.stringify(await state())) }
  const relaunch = async url => { await app.reLaunch(url); app.pageMap.clear(); await delay(200); return idle() }
  const openBusiness = async kind => { await app.evaluate(kind=>{require('utils/page-navigation.js').openBusinessPage('pages/'+kind+'/index');return true},kind);return idle() }
  const document = async kind => { await app.evaluate(kind=>{require('utils/document-navigation.js').openDocument(kind);return true},kind);return idle() }
  const detail = async () => { const picked=await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers.get(r.data.secondaryTopId);const fallback={ts_code:'002148.SZ',symbol:'002148',name:'北纬科技'};
    if(p && /pages\/(monitor|prediction)\/index/.test(p.route)){const stock=p.data.items[0]||fallback;const fixture=!p.data.items.length;if(fixture)p.setData({items:[stock]});p.openStock({currentTarget:{dataset:{code:stock.ts_code}}});return{code:stock.ts_code,navigationFixture:fixture}}
    r.openStockDetail(fallback);return{code:fallback.ts_code,navigationFixture:false}});await idle();return picked }
  const back = async mode => {
    const before=await idle(),leaving=before.ids.at(-1),parent=before.ids.at(-2),expected=before.routes.slice(0,-1)
    app.pageMap.clear();const page=await app.currentPage(),child=await page.$('#screen-'+leaving)
    // Toggle the actual singleton's show property. Its real beforeleave /
    // afterleave events must start exactly one visual pop. This is not a phone
    // edge gesture; renderer displacement and source visibility are measured.
    if(mode==='system') await app.evaluate(()=>{getCurrentPages().slice(-1)[0].setData({secondaryBackOpen:false});return true})
    else await (await page.$('#secondary-header-'+leaving)).callMethod('back')
    await delay(65)
    const moving=await state(),movingChild=await page.$('#screen-'+leaving),rect={...await movingChild.offset(),...await movingChild.size()}
    assert.deepEqual(moving.routes,expected,mode+' prepares exactly one parent')
    assert.equal(moving.motion,'pop');assert.equal(moving.views.length,before.views.length)
    assert(rect.left>0 && rect.left<rect.width,'outgoing shell moves right exactly once: '+JSON.stringify({mode,before,moving,rect}))
    let parentRect=null
    if(parent){const under=await page.$('#screen-'+parent);parentRect={...await under.offset(),...await under.size()};assert(Math.abs(parentRect.left)<1 && parentRect.width>300 && parentRect.height>500,'actual source stays fully visible and stationary during child exit; never expose Home first')}
    assert.equal(await movingChild.style('animation-duration'),'0.3s')
    const overlayBackground = await (await page.$('.secondary-overlay')).style('background-color')
    assert.equal(overlayBackground,'rgba(0, 0, 0, 0)','final return must reveal the root rather than a blank overlay')
    frames.push({mode,overlayBackground,from:before.routes.at(-1),to:expected.at(-1)||before.root,child:rect,parent:parentRect})
    const after=await idle();assert.deepEqual(after.routes,expected);assert.equal(after.views.length,expected.length);assert.equal(after.nativeDepth,1)
    app.pageMap.clear();const current=await app.currentPage(),screens=await current.$$('.secondary-screen');assert.equal(screens.length,expected.length)
    let visible=0;for(const screen of screens){const size=await screen.size();if(size.width>0&&size.height>0)visible++}assert.equal(visible,expected.length?1:0,'only settled top screen is visible')
    // A stale callback from this child is scoped to its own removed entry.
    await app.evaluate(epoch=>{const r=getCurrentPages().slice(-1)[0];r.onSecondaryContainerLeave({currentTarget:{dataset:{epoch}}});return true},before.epoch)
    assert.deepEqual((await state()).routes,expected)
    return after
  }
  try {
    for(const mode of ['button','system']) {
      for(const source of ['home','monitor','prediction']) {
        await relaunch('/pages/stock/index')
        if(source!=='home')await openBusiness(source)
        const sourceState=await state()
        await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0],id=r.data.secondaryTopId;r._navAuditSource=id?r._secondaryControllers.get(id):r;return true})
        const picked=await detail();await back(mode)
        const retained=await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0],p=r.data.secondaryTopId?r._secondaryControllers.get(r.data.secondaryTopId):r;return p===r._navAuditSource});assert(retained,'restore source controller, not a rebuilt screen')
        assert.deepEqual((await state()).routes,sourceState.routes)
        if(source!=='home')await back(mode)
        assert.deepEqual((await state()).routes,[])
        if(source!=='home'){await openBusiness(source);await back(mode);assert.deepEqual((await state()).routes,[],'repeat entry leaves no phantom history')}
        checks.push({mode,path:source+' → detail → '+source+(source==='home'?'':' → home'),picked,sourceControllerRetained:true,passed:true})
      }
      for(const kind of ['rules','user','privacy']) {
        await relaunch('/pages/my/index');await document(kind);await back(mode)
        assert.equal((await state()).root,'pages/my/index');assert.deepEqual((await state()).routes,[])
        checks.push({mode,path:'my → '+kind+' → my',passed:true})
      }
    }
    // Deeper legacy/shared navigation still returns one level at a time.
    await relaunch('/pages/stock/index');await openBusiness('prediction');await detail();await document('user');await document('privacy')
    for(let n=0;n<4;n++)await back(n%2?'button':'system')
    assert.deepEqual((await state()).routes,[]);checks.push({path:'home → prediction → detail → user → privacy; mixed one-level returns',passed:true})
    for(const from of ['monitor','prediction']){
      await relaunch('/pages/stock/index');await openBusiness(from);await detail()
      await app.evaluate(()=>{require('utils/page-navigation.js').openMainPage('pages/my/index');return true});await delay(500);assert.equal((await state()).root,'pages/my/index');assert.deepEqual((await state()).routes,[])
      await app.evaluate(()=>{require('utils/page-navigation.js').openMainPage('pages/stock/index');return true});await delay(500);assert.deepEqual((await state()).routes,[])
      checks.push({path:'home → '+from+' → detail → tab my → tab home',passed:true})
    }
    for(const root of ['stock','my','rules','detail']){
      await relaunch('/pages/'+root+'/index?ts_code=002148.SZ&from=stock_share');await idle();const shared=await state();assert.deepEqual(shared.routes,['pages/detail/index']);await back('system');assert.deepEqual((await state()).routes,[])
      checks.push({path:'cold shared '+root+' → default detail → '+shared.root,passed:true})
    }
    await relaunch('/pages/stock/index');await openBusiness('monitor');await detail()
    const resumeBefore=await state()
    await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0];r._navAuditDetail=r._secondaryControllers.get(r.data.secondaryTopId);r.onHide();r.onShow();return true})
    assert.deepEqual((await state()).routes,resumeBefore.routes)
    assert(await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0];return r._secondaryControllers.get(r.data.secondaryTopId)===r._navAuditDetail}))
    await back('system');await back('button')
    checks.push({path:'monitor → detail → native reader/background lifecycle hide/show → same detail → monitor → home',passed:true,limitation:'Lifecycle invocation only; actual PDF reading was already user-confirmed'})
    const report={passed:true,executedAtUtc:new Date().toISOString(),release:require('../../release-info'),environment:'WeChat Developer Tools WebView; official singleton show drives real system callbacks, independent visible shell animation; physical gesture not emulated',realDevice:false,productionWrites:false,storageWrites:false,checks,frames,limitation:'Actual iOS/Android finger swipe and render composition require user verification'}
    if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify(report,null,2)+'\n')
    console.log(JSON.stringify({passed:true,paths:checks.length,movingFrames:frames.length}))
  } catch(error) {
    if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify({passed:false,executedAtUtc:new Date().toISOString(),checks,frames,error:String(error)},null,2)+'\n')
    throw error
  } finally { await app.reLaunch('/pages/stock/index');await app.disconnect() }
}
run().catch(error=>{console.error(error);process.exitCode=1})
