const assert = require('node:assert/strict')
const Module = require('module'), original = Module._load
let handler, calls = []
Module._load = function(name, parent) {
  if (name === './request' && parent.filename.endsWith('/utils/api.js')) return { request: options => {
    calls.push(options); return handler(options)
  } }
  return original.apply(this, arguments)
}
const api = require('./api'); Module._load = original
const codes = ['600000.SH','600825.SH']
const s1 = () => ({ dataset_id: 'same', dataset_version: 'same', pool_hash:'p', pool_version:'p', rule_version:'v76', time_context_id:'now',
  items: codes.map(ts_code => ({ ts_code })), realtimeRefreshAllowed:true, read_token:{value:'watch-token'} })
const context = () => ({ ...s1(), s1:s1() })
async function run() {
  let displayed
  handler = async options => options.url==='/api/v2/context' ? {data:context()} : {data:{...s1(), items:codes.map(ts_code=>({ts_code,change:'+2%'}))}}
  const result = await api.refreshWatchlistDetails(codes.slice().reverse(), {onS1: data=>{displayed=data}})
  assert.equal(calls.length,2)
  assert.equal(calls[0].data.security_id,codes.join(','))
  assert.equal(calls[0].data.include_s1,'1')
  assert.equal(calls[1].data.page,'watchlist')
  assert.equal(calls[1].data.security_id,codes.join(','))
  assert.equal(calls[1].data.read_token,'watch-token')
  assert.equal(displayed.items.length,2)
  assert.equal(result.items[0].change,'+2%')
  calls=[]
  await api.refreshWatchlistDetails(codes, {realtime:false})
  assert.equal(calls.length,1,'boundary reads only S1')
  calls=[]
  handler = async options => options.url==='/api/v2/context' ? {data:context()} : Promise.reject(new Error('quote failure'))
  assert.equal((await api.refreshWatchlistDetails(codes)).result_state,'stale')
  calls=[]
  handler = async () => { const data=context();data.s1.items.push({ts_code:'000001.SZ'});return {data} }
  await assert.rejects(api.refreshWatchlistDetails(codes), /授权范围/)
  assert.equal(calls.length,1,'expanded/altered members must not reach S2')
  handler=async()=>Promise.reject(Object.assign(new Error('unsupported page'),{code:40001}))
  await assert.rejects(api.refreshWatchlistDetails(codes), error=>error.batchUnsupported)
  const prior=calls.length
  await assert.rejects(api.refreshWatchlistDetails(codes), error=>error.batchUnsupported)
  assert.equal(calls.length,prior,'older backend capability failure is cached locally')
  console.log('watchlist API tests passed: bounded batch S1/S2, scope binding, S1-only boundary, partial failure, immutable membership and347 fallback')
}
run().catch(error=>{console.error(error);process.exitCode=1})
