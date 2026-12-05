// Local renderer and request-count checks; no storage or production writes.
const auto=require('miniprogram-automator'),assert=require('node:assert/strict'),fs=require('node:fs')
const delay=ms=>new Promise(r=>setTimeout(r,ms)), rootDir=require('node:path').resolve(__dirname,'../../..')
;(async()=>{
 const app=await auto.connect({wsEndpoint:'ws://127.0.0.1:9423'}),shots=fs.mkdtempSync('/tmp/stock303-feedback8-'),checks=[]
 async function ready(kind){for(let i=0;i<180;i++){const ok=await app.evaluate(kind=>{const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers?.get(r.data.secondaryTopId);return !!p&&!r.data.secondaryBusy&&(kind==='detail'?!!p.stockReadResult&&!p.data.detailLoading:!p.data.loading&&!p.data.refreshing&&Array.isArray(p.data.items))},kind);if(ok)return;await delay(100)}throw Error('timeout '+kind)}
 async function current(){app.pageMap.clear();const r=await app.currentPage();return r.$('#'+await r.data('secondaryTopId'))}
 async function back(){await app.evaluate(()=>{getCurrentPages().slice(-1)[0].closeSecondary();return true});await delay(450)}
 try{
  await app.reLaunch('/pages/stock/index')
  await app.evaluate(()=>{getCurrentPages().slice(-1)[0].openStockDetail({ts_code:'002242.SZ',name:'九阳股份',symbol:'002242'});return true});await ready('detail');await delay(300)
  const fixtures=JSON.parse(fs.readFileSync(rootDir+'/server/fixtures/display_reported_20261202.json','utf8')).items
  for(const fixture of fixtures){
   const observed=await app.evaluate(f=>{const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers.get(r.data.secondaryTopId),base={...p.stockReadResult,...f,monitoring:null,monitoringFacts:[],currentPrice:p.stockReadResult.currentPrice};p.renderStockDetail(base,{items:[]},{ts_code:f.ts_code,name:f.name,symbol:f.symbol},p.detailRequestId);return {name:f.name,badges:p.data.detail.displayBadges.map(b=>b.label),summary:p.data.detail.monitoringSummaries}},fixture)
   assert.deepEqual(observed.badges,fixture.symbol==='002242'?['监管中']:['无异动']);checks.push(observed)
  }
  const d=await current(),line=await d.$('.monitoring-period-line'),count=await d.$('.monitoring-countdown')
  assert.match(await line.text(),/监管日期：2026-12-01 ～ 2026-12-14.*剩余.*12.*天/)
  assert.equal(await count.text(),'12');assert.equal(await count.style('color'),'rgb(192, 39, 30)')
  assert(parseFloat(await count.style('margin-left'))>4);assert.equal(await d.$('.monitoring-summary .status-section-title'),null)
  checks.push({countdownText:await line.text(),spacing:[await count.style('margin-left'),await count.style('margin-right')]})
  await app.screenshot({path:shots+'/regulated-countdown.png'})
  const report=JSON.parse(fs.readFileSync(rootDir+'/releases/3.0.3/verification/suspension-quanzhu-official-20261202.json','utf8'))
  const context=await app.evaluate(info=>{const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers.get(r.data.secondaryTopId),raw=p.stockReadResult;const value={...raw,stockState:{...raw.stockState,tradingState:'suspended',suspension:info}};p.renderStockDetail(value,{items:[]},p.data.selected,p.detailRequestId);return p.data.detail.explanation.context},report.results[0].display)
  assert.deepEqual(context,['自 2026-12-01 开始停牌','停牌原因：公司将就股票交易波动情况进行停牌核查']);checks.push({suspension:context,officialEvidenceLocal:true});await app.screenshot({path:shots+'/official-suspension.png'})
  await back()
  await app.evaluate(()=>{getCurrentPages().slice(-1)[0].openBusinessPage('pages/prediction/index');return true});await ready('prediction');await delay(200)
  const prediction=await current(),top=await prediction.$('.prediction-top'),bottom=await prediction.$('.prediction-middle')
  assert(top,'live prediction cards required for layout check');const halves=[Number((await top.size()).height),Number((await bottom.size()).height)]
  assert(Math.abs(halves[0]-halves[1])<1);assert.equal(await bottom.style('border-top-width'),'0px');await app.screenshot({path:shots+'/prediction-halves.png'})
  const first=await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers.get(r.data.secondaryTopId);return {items:p.data.items,requests:(getApp().globalData.requestPerformance||[]).filter(x=>/predictions|realtime|v2\/context|v2\/jobs/.test(x.path))}})
  await back();const start=Date.now();await app.evaluate(()=>{getCurrentPages().slice(-1)[0].openBusinessPage('pages/prediction/index');return true});await ready('prediction');await delay(100)
  const second=await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0],p=r._secondaryControllers.get(r.data.secondaryTopId);return {items:p.data.items,requests:(getApp().globalData.requestPerformance||[]).filter(x=>/predictions|realtime|v2\/context|v2\/jobs/.test(x.path))}})
  assert.deepEqual(second.items,first.items,'same-phase revisit retains list');assert.deepEqual(second.requests,first.requests,'reopen does not send new prediction GET/S2')
  checks.push({predictionHalves:halves,border:'0px',reopenMs:Date.now()-start,newBusinessRequests:0,networkBaseline:'347; local frontend only'})
  await back();await app.evaluate(()=>{getCurrentPages().slice(-1)[0].openBusinessPage('pages/monitor/index');return true});await ready('monitor');await delay(100)
  const monitor=await current(),mt=await monitor.$('.monitor-row-top'),mb=await monitor.$('.monitor-row-bottom'),mh=[Number((await mt.size()).height),Number((await mb.size()).height)]
  assert(Math.abs(mh[0]-mh[1])<1);assert.equal(await mb.style('border-top-width'),'0px');checks.push({monitorHalves:mh,border:'0px'});await app.screenshot({path:shots+'/monitor-halves.png'})
  if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify({passed:true,executedAtUtc:new Date().toISOString(),environment:'WeChat Developer Tools simulator; six captured347 samples and official suspension renderer fixture',realDevice:false,productionWrites:false,screenshotDirectory:shots,checks},null,2)+'\n')
  console.log(JSON.stringify({passed:true,checks:checks.length,screenshotDirectory:shots}))
 }finally{await app.evaluate(()=>{const r=getCurrentPages().slice(-1)[0];r?._stockViews?.clear();r?._watchlistSummaries?.clear();for(const p of r?._secondaryControllers?.values()||[]){p?._stockViews?.clear();p?._watchlistSummaries?.clear()}return true});await app.reLaunch('/pages/stock/index');await app.disconnect()}
})().catch(e=>{console.error(e);process.exitCode=1})
