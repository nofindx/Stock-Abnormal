// Actual WXML/canvas checks. Fixtures stay in memory; no real album or production writes.
const assert = require('node:assert/strict'), fs = require('node:fs')
const auto = require('miniprogram-automator')
const { TOOL_DISCLAIMER } = require('../../utils/tool-copy')
const wait = ms => new Promise(resolve => setTimeout(resolve,ms))
async function run() {
 const app = await auto.connect({wsEndpoint:process.env.STOCK_NATIVE_WS || 'ws://127.0.0.1:9426'})
 const out = process.argv[2] || '/tmp/stock307-native';fs.mkdirSync(out,{recursive:true})
 const rect = async element => ({...await element.offset(),...await element.size()})
 const results=[]
 try {
  await app.reLaunch('/pages/stock/index');app.pageMap.clear();let page=await app.currentPage()
  assert.deepEqual(await app.evaluate(()=>getApp().globalData.releaseInfo), require('../../release-info'))
  const original=await page.data()
  await page.setData({watchlistItems:[],detail:null,detailLoading:false,detailError:'',selected:null,query:''})
  await wait(200)
  assert.equal(await (await page.$('.business-footer-title')).text(),'源自异动助手')
  const homeDisclaimer=await page.$('.business-footer-disclaimer')
  assert.equal((await homeDisclaimer.text()).replace(/\s/g,''),TOOL_DISCLAIMER.replace(/\s/g,''))
  assert((await homeDisclaimer.wxml()).includes('components/disclaimer-bar/index'), 'shared global component is rendered inside its host')
  const guide=await rect(await page.$('.guide-card')),notice=await rect(homeDisclaimer)
  const homeBrand=await rect(await page.$('.business-footer-row'))
  const disclaimerGap=homeBrand.top-notice.top-notice.height
  assert.equal(await page.$('.guide-disclaimer'),null)
  assert(notice.top>=guide.top+guide.height && disclaimerGap>=0)
  assert.equal(await (await page.$('.business-footer-link[data-page="pages/prediction/index"]')).text(),'规则测算')
  await app.screenshot({path:out+'/home-tool.png'})
  results.push({page:'Home',guide,notice,brand:homeBrand,disclaimerGap,text:await homeDisclaimer.text()})
  await app.evaluate(()=>getCurrentPages().slice(-1)[0].openBusinessPage('pages/prediction/index'))
  await wait(800);app.pageMap.clear();page=await app.currentPage();const prediction=await page.$('#'+await page.data('secondaryTopId'))
  assert(prediction)
  assert.deepEqual(await Promise.all((await prediction.$$('.segment')).map(e=>e.text())),['当日测算','次日测算'])
  assert.equal(await prediction.$('.tool-calculation-basis'),null)
  assert.equal((await (await prediction.$('.business-footer-disclaimer')).text()).replace(/\s/g,''),TOOL_DISCLAIMER.replace(/\s/g,''))
  const predictionNotice=await rect(await prediction.$('.business-footer-disclaimer')),predictionBrand=await rect(await prediction.$('.business-footer-row'))
  assert(Math.abs(predictionBrand.top-predictionNotice.top-predictionNotice.height-disclaimerGap)<1)
  await app.screenshot({path:out+'/measurement.png'})
  results.push({page:'Measurement',sharedDisclaimer:true,notice:predictionNotice,brand:predictionBrand,tabs:['当日测算','次日测算']})
  await page.callMethod('closeSecondary');await wait(400)
  await app.evaluate(()=>getCurrentPages().slice(-1)[0].openBusinessPage('pages/monitor/index'))
  await wait(800);app.pageMap.clear();page=await app.currentPage();const monitor=await page.$('#'+await page.data('secondaryTopId'))
  assert.equal((await (await monitor.$('.business-footer-disclaimer')).text()).replace(/\s/g,''),TOOL_DISCLAIMER.replace(/\s/g,''))
  const monitorNotice=await rect(await monitor.$('.business-footer-disclaimer')),monitorBrand=await rect(await monitor.$('.business-footer-row'))
  assert(Math.abs(monitorBrand.top-monitorNotice.top-monitorNotice.height-disclaimerGap)<1)
  await app.screenshot({path:out+'/monitor.png'})
  results.push({page:'Monitor',sharedDisclaimer:true,notice:monitorNotice,brand:monitorBrand})
  await page.callMethod('closeSecondary');await wait(400)
  const fixture=JSON.parse(fs.readFileSync(require('node:path').join(__dirname,'../../../server/fixtures/display_reported_20261203.json'))).items[0]
  await app.evaluate(stock=>getCurrentPages().slice(-1)[0].openStockDetail(stock),fixture)
  await wait(1000)
  const result=await app.evaluate(raw=>{
   const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers.get(r.data.secondaryTopId)
   p.detailRequestId=(p.detailRequestId||0)+1
   const day=new Date(Date.now()+8*3600000).toISOString().slice(0,10).replace(/-/g,'')
   const detail={...raw,currentPrice:'12.34',change:'+1.00%',tradeDate:day,monitoring:null,monitoringRecords:[],monitoringFacts:[],
    ruleApplicability:{applicable:true},stockState:{...raw.stockState,tradingState:'normal',marketDataState:'available'},
    dataQuality:{...raw.dataQuality,isComplete:true,ruleFacts:{status:'available'}},
    nextDayForecast:{available:true,baseTradeDate:day,targetTradeDate:'20991230',rules:[]},
    warnings:raw.warnings.map(w=>({...w,up:0,down:0,exact_count:0,value:'0%',upValue:'0%',downValue:'0%',upTriggered:false,downTriggered:false,pendingEvents:[],availability:'available'}))}
   p.renderStockDetail(detail,{items:[]},detail,p.detailRequestId)
   return {badges:p.data.detail.displayBadges.map(b=>b.label),explanation:p.data.detail.explanation}
  },fixture)
  assert.deepEqual(result.badges,['无异动'])
  assert(result.explanation.forecastTitle.includes('收盘数据测算'))
  assert.equal(result.explanation.forecastText,'未发现下一交易日可达到阈值的规则')
  let detail
  for(let n=0;n<50;n++) {
   await wait(100);app.pageMap.clear();page=await app.currentPage()
   detail=await page.$('#'+await page.data('secondaryTopId'));if(detail)break
  }
  if(!detail) {
   const state=await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0];return {route:r.route,top:r.data.secondaryTopId,views:r.data.secondaryViews,kinds:[...r._secondaryControllers.keys()]}})
   console.log('detail selector diagnostic',JSON.stringify(state))
   const screen=await page.$('.secondary-screen-active');if(screen)console.log('active WXML',(await screen.wxml()).slice(0,1500))
   throw Error('Native detail component not selectable')
  }
  assert.equal((await (await detail.$('.business-footer-disclaimer')).text()).replace(/\s/g,''),TOOL_DISCLAIMER.replace(/\s/g,''))
  const exportNotice=await detail.$('.stock-disclaimer-export')
  assert.equal(await exportNotice.attribute('data-export-text'),TOOL_DISCLAIMER)
  const end=await rect(exportNotice),brand=await rect(await detail.$('.business-footer-row'))
  assert(end.top+end.height<=brand.top)
  assert(Math.abs(brand.top-end.top-end.height-disclaimerGap)<1)
  await app.evaluate(()=>{
   wx.__toolOriginalAlbum=wx.saveImageToPhotosAlbum
   wx.saveImageToPhotosAlbum=options=>{getApp().globalData.__toolSaved=options.filePath;options.success({})}
   const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers.get(r.data.secondaryTopId)
   p.saveStockPage();return true
  })
  let image
  for(let n=0;n<100;n++){image=await app.evaluate(()=>getApp().globalData.__toolSaved||'');if(image)break;await wait(100)}
  assert(image,'actual stock-save canvas exports the visible disclaimer')
  fs.writeFileSync(out+'/detail-saved.png',Buffer.from(await app.evaluate(p=>wx.getFileSystemManager().readFileSync(p,'base64'),image),'base64'))
  await app.screenshot({path:out+'/detail.png'})
  results.push({page:'Detail',...result,notice:end,brand,savedImage:true})
  await page.callMethod('closeSecondary');await wait(400)
  await page.setData({watchlistItems:[{...fixture,metrics:[],badges:[{key:'safe',state:'safe',label:'无异动',tone:'safe'}],change:'+1.00%',changeClass:'up'}]})
  assert.equal(await (await page.$('.stock-navigation-title')).text(),'自选')
  assert.equal(await (await page.$('.watchlist-title text')).text(),'自选')
  assert.equal((await (await page.$('.business-footer-disclaimer')).text()).replace(/\s/g,''),TOOL_DISCLAIMER.replace(/\s/g,''))
  await app.screenshot({path:out+'/watchlist-title.png'})
  await page.setData({watchlistItems:original.watchlistItems})
  const verifyGlobalFooter = async (scope, name, hidden = false) => {
   const footer = await scope.$('.business-footer-disclaimer')
   if (hidden) {
    assert.equal(footer,null,name+' excludes the additional two-line footer disclaimer')
    const row=await rect(await scope.$('.business-footer-row'))
    assert(row.width>0 && row.height>0,name+' retains its brand footer')
    results.push({page:name,disclaimerHidden:true,brand:row})
    return
   }
   assert(footer, name+' has the shared disclaimer')
   assert.equal((await footer.text()).replace(/\s/g,''),TOOL_DISCLAIMER.replace(/\s/g,''))
   const box=await rect(footer),row=await rect(await scope.$('.business-footer-row'))
   assert(box.height>=29 && row.top>=box.top+box.height, name+' has room for both legal lines above its brand')
   results.push({page:name,notice:box,brand:row,twoLineText:true})
  }
  for (const root of ['quotes','my']) {
   await app.callWxMethod('switchTab',{url:'/pages/'+root+'/index'});await wait(500)
   app.pageMap.clear();page=await app.currentPage()
   await verifyGlobalFooter(page,root,root==='quotes')
   await app.screenshot({path:out+'/'+root+'-global-footer.png'})
  }
  for (const [name,kind] of [['Rules','rules'],['UserAgreement','user'],['Privacy','privacy']]) {
   await page.callMethod('openDocument',kind);await wait(600)
   app.pageMap.clear();page=await app.currentPage()
   const scope=await page.$('#'+await page.data('secondaryTopId'))
   assert(scope,name+' is opened in the actual secondary host')
   await verifyGlobalFooter(scope,name,true)
   await page.callMethod('closeSecondary');await wait(400)
  }
  fs.writeFileSync(out+'/tool-native.json',JSON.stringify({passed:true,version:require('../../release-info').miniProgramVersion,executedAtUtc:new Date().toISOString(),realDevice:false,storageWrites:false,actualAlbumWrites:false,productionWrites:false,results},null,2)+'\n')
  console.log('native tool copy/disclaimer checks passed')
 } finally {
  await app.evaluate(()=>{if(wx.__toolOriginalAlbum){wx.saveImageToPhotosAlbum=wx.__toolOriginalAlbum;delete wx.__toolOriginalAlbum}delete getApp().globalData.__toolSaved;return true}).catch(()=>{})
  await app.reLaunch('/pages/stock/index').catch(()=>{})
  await app.disconnect()
 }
}
run().catch(e=>{console.error(e);process.exitCode=1})
