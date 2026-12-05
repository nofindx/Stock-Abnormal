const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path')
const NativeDate=Date,clock=NativeDate.parse('2026-12-02T18:00:00+08:00')
global.Date=class extends NativeDate{constructor(...args){super(...(args.length?args:[clock]))}static now(){return clock}}
const {presentStockSignals}=require('../pages/stock/controller'),{stockStatus,stockExplanation}=require('./stock-status'),{summarize}=require('./watchlist')
const fixture=JSON.parse(fs.readFileSync(path.join(__dirname,'../../server/fixtures/display_reported_20261202.json'),'utf8'))
for(const detail of fixture.items){
 const before=JSON.stringify(detail.warnings),signals=presentStockSignals(detail,detail),status=stockStatus(detail,signals)
 const watch=summarize(detail,signals)
 const expected=detail.ts_code==='002242.SZ'?['监管中']:['无异动']
 assert.deepEqual(status.badges.map(b=>b.label),expected,detail.name+' detail must not invent forecast or3day risk')
 assert.deepEqual(watch.badges.map(b=>b.label),expected,detail.name+' watchlist must match detail')
 assert.equal(JSON.stringify(detail.warnings),before,detail.name+' metrics cannot be changed by filtering summaries')
 assert(!stockExplanation(detail,signals,status).calculation.some(line=>line.includes('已触发')),detail.name)
}
console.log('six real reported stocks passed:奥雅/中京/华胜/常山/荣联 safe,九阳 regulated; detail/watchlist parity and immutable four metrics')

const updated=JSON.parse(fs.readFileSync(path.join(__dirname,'../../server/fixtures/display_reported_20261203.json'),'utf8')).items[0]
const sourceBefore=JSON.stringify(updated),newSignals=presentStockSignals(updated,updated)
assert.equal(newSignals.warnings[1].currentText,'3次上涨')
assert.equal(newSignals.warnings[1].countLimit,4)
assert.equal(newSignals.warnings[1].tone,'warning','four metrics retain their original progress coloring')
assert.deepEqual(stockStatus(updated,newSignals).badges.map(b=>b.label),['无异动'],'3/4 by itself is not a valid same-direction forecast')
assert.deepEqual(summarize(updated,newSignals).badges.map(b=>b.label),['无异动'])
const predicted={...updated,nextDayForecast:{...updated.nextDayForecast,rules:[{ruleKey:'same_direction_10d',direction:'up',rule:'有效同向候选'}]}}
assert.deepEqual(stockStatus(predicted,presentStockSignals(predicted,predicted)).badges.map(b=>b.label),['10 日同向'],'an actual upward candidate still displays')
const reached={...updated,warnings:updated.warnings.map((w,i)=>i===1?{...w,up:'4',exact_count:4}:w)}
assert.deepEqual(stockStatus(reached,presentStockSignals(reached,reached)).badges.map(b=>b.label),['触发'],'actual4/4 threshold remains a trigger')
assert.equal(JSON.stringify(updated),sourceBefore)
console.log('Changshan refreshed3/4 sample passed: no invented count capsule, real candidate/4-of4 preserved, immutable metrics')
