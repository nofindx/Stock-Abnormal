const assert=require('assert')
const fs=require('fs')
const path=require('path')
const api=require('../utils/api')
const {client}=require('../utils/ads-config')
let definition
global.Page=v=>{definition=v}
const app={globalData:{}}
global.getApp=()=>app
let advertisements=[], notices=[], nativeSingleton
global.wx={
  getStorageSync:()=>[],setStorageSync(){},removeStorageSync(){},
  showToast:v=>notices.push(v.title),getAppBaseInfo:()=>({SDKVersion:'3.8.8'}),
  showModal:v=>v.success({confirm:true}),
  createRewardedVideoAd:options=>{
    if(!options.multiton && nativeSingleton)return nativeSingleton
    const ad={unitId:options.adUnitId,destroyed:false,close:null,onClose(fn){this.close=fn},offClose(){},onError(){},offError(){},destroy(){this.destroyed=true},
      show(){return this.destroyed?Promise.reject(Error('destroyed singleton')):Promise.resolve()},
      load(){return this.destroyed?Promise.reject(Error('destroyed singleton')):Promise.resolve()}}
    if(!options.multiton)nativeSingleton=ad
    advertisements.push(ad);return ad
  }
}
function page(name){
  delete require.cache[require.resolve(name)]
  require(name)
  return {...definition,data:JSON.parse(JSON.stringify(definition.data)),
    setData(values,callback){Object.assign(this.data,values);if(callback)callback()}}
}
const tick=async()=>{for(let i=0;i<20;i++)await Promise.resolve()}
const detail=(code='000001.SZ',day='20261112')=>({
  ts_code:code,symbol:code.split('.')[0],name:'测试',tradeDate:day,currentPrice:'10',change:'+1.00%',
  simulationApplicability:{applicable:true},futureTradeDates:[day==='20261112'?'20261113':'20261116','20261116'],
  simulationBase:{stock:[1,2],index:[0,0],dates:['20261111',day]},
  stockState:{marketDataState:'complete'},dataQuality:{ruleFacts:{status:'complete'},isComplete:true},
  warnings:[],monitoringFacts:[],nextDayForecast:{available:true,baseTradeDate:day,targetTradeDate:'20261113',rules:[]}
})
async function run(){
  const markup=name=>fs.readFileSync(path.join(__dirname,name,'index.wxml'),'utf8')
  const stockMarkup=markup('stock')
  assert(!stockMarkup.includes('class="history-row"'))
  assert(stockMarkup.indexOf('placement="home_history_below"') > stockMarkup.indexOf('class="search-wrap"'))
  assert(stockMarkup.indexOf('placement="home_history_below"') < stockMarkup.indexOf('class="watchlist-head"'))
  assert(stockMarkup.indexOf('placement="stock_simulation_above"')<stockMarkup.indexOf('class="section simulation-section'))
  assert.strictEqual((stockMarkup.match(/<official-ad /g)||[]).length,2)
  assert(stockMarkup.includes('allowed="{{!nativeDetail && !secondaryOpen && (!inlineComponent || active)}}"'), 'Home ad never appears in detail or while Home is covered')
  assert(stockMarkup.includes('home-ad-frame-visible') && stockMarkup.includes('showAdPlaceholders && !homeAdLoaded'), 'Placeholder reservation requires the explicit preview switch')
  assert.equal(require('../ui-config').showAdPlaceholders, false, 'default layout has no empty ad reservation')
  assert(stockMarkup.includes('allowed="{{(!inlineComponent || active) && !!detail && !detailLoading && !detailError}}"'), 'simulation ad requires the active view and available detail')
  for (const name of ['rules', 'privacy', 'my']) assert(!markup(name).includes('<official-ad'), 'native documents and My contain no ads')
  for(const name of ['prediction','monitor']){
    const text=markup(name)
    assert.strictEqual((text.match(/<official-ad /g)||[]).length,1)
    assert(text.indexOf('<official-ad ')<text.indexOf('templates/business-footer.wxml'))
  }
  const quoteMarkup=markup('quotes')
  assert.strictEqual((quoteMarkup.match(/<official-ad /g)||[]).length,1,'quote page reuses the shared official ad component')
  assert(quoteMarkup.includes('placement="quotes_top"'))
  assert(quoteMarkup.includes('allowed="{{quoteAdsEnabled && !secondaryOpen}}"'))
  assert(quoteMarkup.indexOf('class="quotes-banner-wrap"') < quoteMarkup.indexOf('placement="quotes_top"'))
  assert(quoteMarkup.indexOf('placement="quotes_top"') < quoteMarkup.indexOf('class="quotes-paper"'))
  assert(quoteMarkup.indexOf('class="quotes-paper"') < quoteMarkup.indexOf('可以下拉刷新更新当前语录库哦'))
  assert(quoteMarkup.indexOf('可以下拉刷新更新当前语录库哦') < quoteMarkup.indexOf('class="quotes-actions"'))
  const monitorMarkup=markup('monitor')
  assert(monitorMarkup.indexOf('class="filter-row"') < monitorMarkup.indexOf('placement="monitor_footer"'))
  assert(monitorMarkup.indexOf('placement="monitor_footer"') < monitorMarkup.indexOf('class="snapshot-row"'))
  const predictionMarkup=markup('prediction')
  assert(predictionMarkup.indexOf('class="prediction-controls"') < predictionMarkup.indexOf('placement="prediction_footer"'))
  assert(predictionMarkup.indexOf('placement="prediction_footer"') < predictionMarkup.indexOf('class="snapshot-row prediction-snapshot-row"'))
  assert(predictionMarkup.includes('次日测算（交易中）') === false, 'state-specific tab text is derived by the controller')
  assert(!predictionMarkup.includes('完整观看视频，解锁本次页面的次日测算'))
  assert(markup('stock').includes('观看完整视频，解锁该页面完整功能'))
  assert(stockMarkup.indexOf('class="simulation-title') < stockMarkup.indexOf('class="simulation-note simulation-inline-note'))
  assert(stockMarkup.indexOf('class="simulation-note simulation-inline-note') < stockMarkup.indexOf('class="days-picker'))
  assert(!markup('privacy').includes('<official-ad'))
  assert(markup('privacy').includes('小程序可能展示微信官方广告；部分功能可由用户自主选择观看激励视频解锁。'))
  assert(!markup('privacy').includes('广告功能为预留功能'))
  assert(!markup('rules').includes('<official-ad'))
  client.policy=async()=>({mode:'rewarded',ready:true,unitId:'adunit-test'})
  api.getStockDetail=async()=>detail()
  let stock=page('./stock/index')
  stock.onLoad({})
  stock.detailRequestId=1
  stock.renderStockDetail(detail(),{items:[]},{ts_code:'000001.SZ'},1)
  stock.data.inputRows[0].stock='5'
  let p=stock.expandSimulation();await tick()
  assert.strictEqual(advertisements.length,1)
  advertisements[0].close({isEnded:true});await p
  assert.strictEqual(stock.data.visibleDays,10)
  assert.strictEqual(stock.data.inputRows[0].stock,'5')
  stock.renderStockDetail({...detail(),currentPrice:'11'},{items:[]},{ts_code:'000001.SZ'},1)
  assert.strictEqual(stock.data.visibleDays,10,'same-day quote refresh preserves unlocked layout')
  assert.strictEqual(stock.data.inputRows[0].stock,'5','same-day quote refresh preserves input')
  api.getStockDetail=async()=>detail()
  await stock.reloadStockS1ForBoundary()
  assert.strictEqual(stock.data.visibleDays,10,'same-day S1 phase change preserves unlocked layout')
  assert.strictEqual(stock.data.inputRows[0].stock,'5','same-day S1 phase change preserves input')
  stock.clearInputs()
  assert.strictEqual(stock.data.visibleDays,10)
  assert.strictEqual(stock.data.inputRows[0].stock,'')
  await stock.expandSimulation()
  assert.strictEqual(advertisements.length,1,'expanded mode does not request another video')
  stock.resetSimulationInputs()
  assert.strictEqual(stock.data.visibleDays,2)
  p=stock.expandSimulation();await tick()
  assert.strictEqual(advertisements.length,2)
  advertisements[1].close({isEnded:false});await p
  assert.strictEqual(stock.data.visibleDays,2)
  stock.data.detail.simulationApplicability={applicable:false,message:'暂不适用'}
  await stock.expandSimulation()
  assert.strictEqual(advertisements.length,2,'IPO must not show rewarded video')
  stock.data.detail.simulationApplicability={applicable:true}
  p=stock.expandSimulation();await tick()
  stock.resetSimulationInputs()
  advertisements[2].close({isEnded:true});await p
  assert.strictEqual(stock.data.visibleDays,2,'old completion cannot expand reset session')
  stock.renderStockDetail(detail('000001.SZ','20261113'),{items:[]},{ts_code:'000001.SZ'},stock.detailRequestId)
  assert.strictEqual(stock.data.visibleDays,2,'new baseline resets')
  stock.onUnload()

  client.policy=async()=>({mode:'rewarded',ready:false})
  const beforeSimulationAdFailure=advertisements.length
  const noAdStock=page('./stock/index')
  noAdStock.onLoad({});noAdStock.detailRequestId=1
  noAdStock.renderStockDetail(detail(),{items:[]},{ts_code:'000001.SZ'},1)
  await noAdStock.expandSimulation()
  assert.strictEqual(noAdStock.data.visibleDays,10,'unavailable video cannot block 10-day simulation')
  assert.strictEqual(advertisements.length,beforeSimulationAdFailure,'unavailable video is not created')
  noAdStock.onUnload()

  let reads=0,quotes=0,statusCalls=0,available=true,target='20261113',fail=false
  client.policy=async()=>({mode:'rewarded',ready:true,unitId:'adunit-test'})
  api.getPredictions=async scope=>{
    reads++;if(fail&&scope==='next_day')throw Error('read failed')
    return {items:[],nextDayAvailable:true,targetTradeDate:scope==='next_day'?target:'20261112'}
  }
  api.refreshPredictions=async()=>{quotes++;return {items:[]}}
  api.getNextPredictionStatus=async()=>{statusCalls++;return {available,targetTradeDate:target,reason:'等待当日初态数据'}}
  const prediction=page('./prediction/index')
  await prediction.onLoad()
  let count=advertisements.length
  prediction.data.nextDayAvailable=false
  prediction.data.nextDayReason='等待当日初态数据'
  const statusesBeforeNoInitialData=statusCalls
  await prediction.switchScope({currentTarget:{dataset:{scope:'next_day'}}})
  assert.strictEqual(advertisements.length,count,'missing initial data does not request the rewarded video')
  assert.strictEqual(statusCalls,statusesBeforeNoInitialData,'missing initial data is gated before reward/status reads')
  assert.strictEqual(prediction.data.scope,'today')
  assert.strictEqual(prediction.data.nextUnlocking,false)
  prediction.data.nextDayAvailable=true
  prediction.data.nextDayReason=''
  available=false
  await prediction.switchScope({currentTarget:{dataset:{scope:'next_day'}}})
  assert.strictEqual(advertisements.length,count,'not ready cannot show video')
  assert.strictEqual(prediction.data.scope,'today')
  available=true;fail=true
  p=prediction.switchScope({currentTarget:{dataset:{scope:'next_day'}}});await tick()
  advertisements[count].close({isEnded:true});await p
  assert.strictEqual(prediction.data.scope,'next_day')
  assert.strictEqual(prediction.data.nextUnlocked,true)
  assert.match(prediction.data.error,/不可用/)
  fail=false
  await prediction.loadData()
  assert.strictEqual(prediction.data.error,'','retry read after reward needs no second video')
  await prediction.switchScope({currentTarget:{dataset:{scope:'today'}}})
  await prediction.switchScope({currentTarget:{dataset:{scope:'next_day'}}})
  assert.strictEqual(advertisements.length,count+1,'same target and page grant reused')
  assert.strictEqual(quotes,0,'tab/award does not request S2')
  await prediction.switchScope({currentTarget:{dataset:{scope:'today'}}})
  target='20261116'
  // A new date/phase discards prior views. Within an unchanged boundary,
  // a tab revisit deliberately restores its already-read target without a GET.
  prediction._scopeViews={}
  p=prediction.switchScope({currentTarget:{dataset:{scope:'next_day'}}});await tick()
  assert.strictEqual(advertisements.length,count+2)
  target='20261117'
  advertisements[count+1].close({isEnded:true});await p
  assert.strictEqual(prediction.data.scope,'today','target changed while viewing cannot enter old pool')
  assert.strictEqual(prediction.data.nextUnlocked,false)
  prediction.onUnload()
  assert(statusCalls>=5)

  // The unqualified/default configuration must retain the original free entry paths.
  client.policy=async()=>({mode:'free',ready:true})
  const beforeFree=advertisements.length, beforeStatus=statusCalls
  stock=page('./stock/index')
  stock.onLoad({});stock.detailRequestId=1
  stock.renderStockDetail(detail(),{items:[]},{ts_code:'000001.SZ'},1)
  stock.data.inputRows[0].stock='3'
  await stock.expandSimulation()
  assert.strictEqual(stock.data.visibleDays,10)
  assert.strictEqual(stock.data.inputRows[0].stock,'3')
  stock.onUnload()
  const freePrediction=page('./prediction/index')
  await freePrediction.onLoad()
  await freePrediction.switchScope({currentTarget:{dataset:{scope:'next_day'}}})
  assert.strictEqual(freePrediction.data.scope,'next_day')
  assert.strictEqual(advertisements.length,beforeFree,'free mode never creates video')
  assert.strictEqual(statusCalls,beforeStatus,'free mode keeps the legacy list read path')
  freePrediction.onUnload()
  client.policy=async()=>({mode:'rewarded',ready:false})
  const beforeNextAdFailure=advertisements.length
  available=true
  const noAdPrediction=page('./prediction/index')
  await noAdPrediction.onLoad()
  await noAdPrediction.switchScope({currentTarget:{dataset:{scope:'next_day'}}})
  assert.strictEqual(noAdPrediction.data.scope,'next_day','unavailable video cannot block a ready next-day list')
  assert.strictEqual(advertisements.length,beforeNextAdFailure,'unavailable next-day video is not created')
  noAdPrediction.onUnload()
  // Both inline views occupy the same native page: playing next-day first
  // must not poison later 10-day attempts or reuse the other slot's unit.
  client.policy=async feature=>({mode:'rewarded',ready:true,unitId:`adunit-${feature}`})
  const replayPrediction=page('./prediction/index')
  await replayPrediction.onLoad()
  const beforeReplays=advertisements.length
  p=replayPrediction.switchScope({currentTarget:{dataset:{scope:'next_day'}}});await tick()
  assert.equal(advertisements.length,beforeReplays+1)
  assert.equal(advertisements[beforeReplays].unitId,'adunit-prediction_next')
  advertisements[beforeReplays].close({isEnded:true});await p
  replayPrediction.onUnload()
  const replayStock=page('./stock/index')
  replayStock.onLoad({});replayStock.detailRequestId=1
  replayStock.renderStockDetail(detail(),{items:[]},{ts_code:'000001.SZ'},1)
  for(let attempt=0;attempt<2;attempt++){
    if(attempt)replayStock.resetSimulationInputs()
    p=replayStock.expandSimulation();await tick()
    const index=beforeReplays+1+attempt
    assert.equal(advertisements.length,index+1,'a new user attempt owns a new native instance')
    assert.equal(advertisements[index].unitId,'adunit-simulation_10d')
    advertisements[index].close({isEnded:true});await p
    assert.equal(replayStock.data.visibleDays,10)
  }
  replayStock.onUnload()
  console.log('ad page integration tests passed: input/refresh/reset, IPO, next readiness/target, retry, S2 isolation, free defaults')
}
run().catch(e=>{console.error(e);process.exitCode=1})
