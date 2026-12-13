const assert = require('assert')
const { createRewardedAccess } = require('./rewarded-access')
const tick = async () => { for(let i=0;i<12;i++) await Promise.resolve() }
function setup(options = {}) {
  const ads = [], messages = []
  let modals = 0
  const api = {
    getAppBaseInfo: () => ({SDKVersion:'3.8.8'}),
    showToast: value => messages.push(value.title),
    showModal: value => { modals++; value.success({confirm:options.consent !== false}) },
    createRewardedVideoAd: creationOptions => {
      const ad = { creationOptions, closes:[], errors:[], showCount:0, destroyed:0,
        onClose(fn){this.closes.push(fn)}, offClose(fn){this.closes=this.closes.filter(x=>x!==fn)},
        onError(fn){this.errors.push(fn)}, offError(fn){this.errors=this.errors.filter(x=>x!==fn)},
        destroy(){this.destroyed++},
        show(){this.showCount++;return options.showFail ? Promise.reject(Error('show')) : Promise.resolve()},
        load(){return options.loadFail ? Promise.reject(Error('load')) : Promise.resolve()},
        close(result){this.closes.slice().forEach(fn=>fn(result))}
      }
      ads.push(ad);return ad
    }
  }
  const controller = createRewardedAccess({
    config:{policy: async () => {
      if(options.policyError) throw Error('config unavailable')
      return options.policy || {mode:'rewarded',ready:true,unitId:'adunit-test'}
    }},
    platform:()=>api,
    consentTimeoutMs: options.consentTimeoutMs === undefined ? 12000 : options.consentTimeoutMs,
    adWatchdogMs: options.adWatchdogMs === undefined ? 45000 : options.adWatchdogMs
  })
  return {controller,ads,messages,api,modals:()=>modals}
}
async function repeatPlaybackRegression() {
  // WeChat defaults to a page-local singleton, even for different ad units.
  // Unlike the simple mock above, a destroyed singleton cannot play again.
  for (const sequence of [['simulation_10d','simulation_10d'], ['prediction_next','simulation_10d'],
    ['simulation_10d','prediction_next'], ['prediction_next','prediction_next']]) {
    let singleton
    const presented=[], instances=[]
    const api={
      getAppBaseInfo:()=>({SDKVersion:'3.8.8'}), showModal:options=>options.success({confirm:true}),
      createRewardedVideoAd(options) {
        if (!options.multiton && singleton) return singleton
        const ad={destroyed:false, closes:new Set(), errors:new Set(),
          onClose(fn){this.closes.add(fn)}, offClose(fn){this.closes.delete(fn)},
          onError(fn){this.errors.add(fn)}, offError(fn){this.errors.delete(fn)},
          destroy(){this.destroyed=true}, load(){return this.destroyed?Promise.reject(Error('destroyed')):Promise.resolve()},
          show(){
            if(this.destroyed)return Promise.reject(Error('destroyed singleton'))
            presented.push(options.adUnitId)
            Promise.resolve().then(()=>this.closes.forEach(fn=>fn({isEnded:true})))
            return Promise.resolve()
          }
        }
        instances.push(ad)
        if(!options.multiton)singleton=ad
        return ad
      }
    }
    const accesses=new Map()
    for(const [index,feature] of sequence.entries()) {
      if(!accesses.has(feature))accesses.set(feature,createRewardedAccess({platform:()=>api,
        config:{policy:async key=>({mode:'rewarded',ready:true,unitId:`adunit-${key}`})}}))
      const access=accesses.get(feature)
      if(index && feature===sequence[0])access.reset()
      assert.equal(await access.request(feature,`visit-${index}`),true)
    }
    assert.deepStrictEqual(presented,sequence.map(feature=>`adunit-${feature}`),
      `${sequence.join(' -> ')} must actually play both videos, not reuse a destroyed singleton`)
    assert.equal(instances.length,2)
    assert(instances.every(ad=>ad.destroyed && ad.closes.size===0 && ad.errors.size===0))
    accesses.forEach(access=>access.dispose())
  }
}
async function run() {
  const s = setup()
  const first = s.controller.request('simulation_10d','stock-A')
  assert.strictEqual(s.controller.request('simulation_10d','stock-A'),first,'duplicate click coalesces')
  await tick()
  assert.strictEqual(s.ads.length,1)
  assert.strictEqual(s.ads[0].showCount,1)
  assert.equal(s.ads[0].creationOptions.multiton,true)
  const callback = s.ads[0].closes[0]
  s.ads[0].close({isEnded:true})
  assert.strictEqual(await first,true)
  callback({isEnded:true})
  assert.strictEqual(s.ads[0].destroyed,1)
  assert.strictEqual(await s.controller.request('simulation_10d','stock-A'),true)
  assert.strictEqual(s.ads.length,1,'same session grant reused')
  const other = s.controller.request('prediction_next','20261113');await tick()
  assert.strictEqual(s.ads.length,2,'other feature needs separate video')
  s.ads[1].close({isEnded:false});assert.strictEqual(await other,false)
  assert.strictEqual(s.controller.has('prediction_next','20261113'),false)
  assert.strictEqual(s.controller.has('simulation_10d','stock-A'),true)
  for(const result of [undefined,{}, {isEnded:1}, {isEnded:false}]) {
    const t=setup(),p=t.controller.request('simulation_10d','key')
    await tick();t.ads[0].close(result);assert.strictEqual(await p,false)
  }
  const reset = setup(), pending=reset.controller.request('simulation_10d','old')
  await tick();reset.controller.reset();reset.ads[0].close({isEnded:true})
  assert.strictEqual(await pending,false,'reset invalidates late success')
  assert.strictEqual(reset.controller.has('simulation_10d','old'),false)
  const disposed=setup(),dp=disposed.controller.request('prediction_next','date')
  await tick();const late=disposed.ads[0].closes[0];disposed.controller.dispose()
  assert.strictEqual(await dp,false);late({isEnded:true});assert.strictEqual(disposed.controller.has('prediction_next','date'),false)
  const cancel=setup({consent:false})
  assert.strictEqual(await cancel.controller.request('simulation_10d','key'),false)
  assert.strictEqual(cancel.ads.length,0)
  const failure=setup({showFail:true,loadFail:true})
  assert.strictEqual(await failure.controller.request('simulation_10d','key'),true,'show/load failures fail open to the calculation')
  assert.strictEqual(failure.ads.length,1)
  assert.strictEqual(failure.ads[0].showCount,1)
  const missing=setup({policy:{mode:'rewarded',ready:false}})
  assert.strictEqual(await missing.controller.request('simulation_10d','key'),true,'missing or unavailable ad config fails open')
  assert.strictEqual(missing.ads.length,0)
  const configFailure=setup({policyError:true})
  assert.strictEqual(await configFailure.controller.request('simulation_10d','key'),true,'configuration failures fail open')
  const missingApi=setup()
  missingApi.api.createRewardedVideoAd=undefined
  assert.strictEqual(await missingApi.controller.request('prediction_next','20261113'),true,'missing video API fails open')
  const free=setup({policy:{mode:'free',ready:false}})
  assert.strictEqual(await free.controller.request('simulation_10d','key'),true)
  assert.strictEqual(free.ads.length,0)
  const unsupported=setup()
  unsupported.api.getAppBaseInfo=()=>({SDKVersion:'2.5.0'})
  assert.strictEqual(await unsupported.controller.request('simulation_10d','key'),true,'unsupported video APIs fail open')
  assert.strictEqual(unsupported.ads.length,0)
  const singletonOnly=setup()
  singletonOnly.api.getAppBaseInfo=()=>({SDKVersion:'2.7.9'})
  assert.equal(await singletonOnly.controller.request('simulation_10d','key'),true,'SDK without multiton uses the free fallback')
  assert.equal(singletonOnly.ads.length,0)
  const oldestMultiton=setup()
  oldestMultiton.api.getAppBaseInfo=()=>({SDKVersion:'2.8.0'})
  const oldestPending=oldestMultiton.controller.request('simulation_10d','key');await tick()
  assert.deepStrictEqual(oldestMultiton.ads[0].creationOptions,{adUnitId:'adunit-test',multiton:true})
  oldestMultiton.ads[0].close({isEnded:true});assert.equal(await oldestPending,true)
  const retry=setup()
  let loads=0
  const createRetryAd=retry.api.createRewardedVideoAd
  retry.api.createRewardedVideoAd=options=>{
    const ad=createRetryAd(options)
    ad.show=function(){
      this.showCount++
      if(this.showCount===1){
        this.errors.slice().forEach(fn=>fn({errMsg:'not ready'}))
        return Promise.reject(Error('same failure from show'))
      }
      return Promise.resolve()
    }
    ad.load=()=>{loads++;return Promise.resolve()}
    return ad
  }
  const retryPending=retry.controller.request('prediction_next','date');await tick()
  assert.equal(loads,1,'onError and show rejection trigger only one load')
  assert.equal(retry.ads[0].showCount,2,'load succeeds and the second show must actually run')
  assert.equal(retry.controller.has('prediction_next','date'),false,'retry must wait for completion, not prematurely fail open')
  retry.ads[0].close({isEnded:true});assert.equal(await retryPending,true)
  const partialRetry=setup()
  const partial=partialRetry.controller.request('simulation_10d','key');await tick()
  partialRetry.ads[0].close({isEnded:false});assert.equal(await partial,false)
  const retryAfterClose=partialRetry.controller.request('simulation_10d','key');await tick()
  assert.equal(partialRetry.ads.length,2,'early close must not prevent another explicit attempt')
  partialRetry.ads[1].close({isEnded:true});assert.equal(await retryAfterClose,true)
  const playbackError=setup()
  const failedPlayback=playbackError.controller.request('prediction_next','20261113');await tick()
  playbackError.ads[0].errors[0]({errMsg:'ad service unavailable'})
  assert.strictEqual(await failedPlayback,true,'video playback errors fail open')
  assert.strictEqual(playbackError.controller.has('prediction_next','20261113'),true)
  const modalFailure=setup()
  modalFailure.api.showModal=options=>options.fail(Error('modal failed'))
  assert.strictEqual(await modalFailure.controller.request('simulation_10d','key'),true,'a platform modal failure fails open')
  const modalTimeout=setup({consentTimeoutMs:0})
  modalTimeout.api.showModal=()=>{}
  assert.strictEqual(await modalTimeout.controller.request('simulation_10d','key'),true,'a stuck platform modal fails open after its bound')
  const adTimeout=setup({adWatchdogMs:0})
  adTimeout.ads.length=0
  adTimeout.api.createRewardedVideoAd=()=>{
    const ad={errors:[],onClose(){},offClose(){},onError(fn){this.errors.push(fn)},offError(){},destroy(){},show(){return new Promise(()=>{})}}
    adTimeout.ads.push(ad);return ad
  }
  assert.strictEqual(await adTimeout.controller.request('prediction_next','20261113'),true,'a stuck video playback fails open after its bound')
  const playing=setup({adWatchdogMs:0})
  const playingPending=playing.controller.request('simulation_10d','key');await tick()
  await new Promise(resolve=>setTimeout(resolve,5))
  assert.equal(playing.controller.has('simulation_10d','key'),false,'loading timeout must not grant or destroy a displayed video')
  assert.equal(playing.ads[0].destroyed,0)
  playing.ads[0].close({isEnded:false});assert.equal(await playingPending,false)
  const stale=setup();let current=true
  const sp=stale.controller.request('simulation_10d','key',()=>current)
  await tick();current=false;stale.ads[0].close({isEnded:true})
  assert.strictEqual(await sp,false)
  await repeatPlaybackRegression()
  console.log('rewarded access tests passed: repeat/cross-slot playback, coalesced retry, full/partial, failures, reset/dispose, compatibility')
}
run().catch(e=>{console.error(e);process.exitCode=1})
