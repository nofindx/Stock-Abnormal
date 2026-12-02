// Renderer fixtures only. No storage or production writes; restore the real Home view.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const auto = require('miniprogram-automator')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
async function run() {
  const app = await auto.connect({ wsEndpoint: 'ws://127.0.0.1:9423' })
  const shots = fs.mkdtempSync('/tmp/stock303-watch-card-')
  const checks = []
  try {
    await app.reLaunch('/pages/stock/index')
    for (let n=0;n<160;n++) {
      if (await app.evaluate(()=>{const p=getCurrentPages().slice(-1)[0];return !p._watchlistLoad && !p.data.watchlistRefreshing})) break
      await delay(100)
    }
    const cards = await app.evaluate(() => {
      const p=getCurrentPages().slice(-1)[0], base=p.data.watchlistItems[0]
      if (!base) throw Error('Existing watchlist required to preserve actual metric rendering')
      const quotes=['+10.00%','-10.00%','+100.00%','-999.99%','+0.00%','+1.00%','—','+12345.67%']
      const badges=[
        {key:'regulated',state:'regulated',tone:'severe',label:'监管中'},
        {key:'suspended',state:'suspended',tone:'severe',label:'停牌'},
        {key:'delisting',state:'delisting',tone:'severe',label:'退市整理'},
        {key:'triggered',state:'triggered',tone:'severe',label:'触发·停牌前'},
        {key:'risk-same_direction_10d',state:'risk',tone:'severe',label:'10 日同向·停牌前'}
      ]
      const items=quotes.map((change,i)=>({...base,...p._watchlist[i],name:i===3?'多状态测试股':'布局测试',state:i===6?'suspended':'regulated',change,changeClass:change[0]==='-'?'down':'up',changeFontSize:Math.max(14,Math.min(24,Math.floor(24*7/Math.max(7,change.length)))),badges:i===3?badges:[badges[0]]}))
      return items
    })
    app.pageMap.clear()
    const root=await app.currentPage()
    await root.setData({watchlistItems:cards,watchMenu:null,detail:null,detailLoading:false,detailError:'',selected:null})
    await delay(300)
    const elements=await root.$$('.watch-card')
    if(elements.length!==8){console.log(JSON.stringify(await app.evaluate(()=>{const p=getCurrentPages().slice(-1)[0];return {route:p.route,detail:!!p.data.detail,loading:p.data.detailLoading,error:p.data.detailError,items:p.data.watchlistItems.length,secondary:p.data.secondaryOpen}})));await app.screenshot({path:shots+'/unexpected.png'})}
    assert.equal(elements.length,8)
    let labelLeft=null,valueLeft=null,valueRight=null
    const rect=async e=>({...await e.offset(),...await e.size()})
    for (let i=0;i<elements.length;i++) {
      const card=elements[i],c=await rect(card),top=await rect(await card.$('.watch-top')),bottom=await rect(await card.$('.watch-metrics'))
      assert(Math.abs(top.height-bottom.height)<1,'equal halves including wrapped badges')
      assert.equal(await (await card.$('.watch-metrics')).style('border-top-width'),'0px')
      const label=await rect(await card.$('.watch-quote-label')),valueElement=await card.$('.watch-change'),value=await rect(valueElement)
      const name=await rect(await card.$('.watch-name'))
      assert.equal(await valueElement.style('text-align'),i===6?'center':'left','numeric text starts after a constant gap; paused dash stays centered')
      assert(c.left+c.width-value.left-value.width>=name.left-c.left,'right blank at least equals the name left inset')
      assert(Math.abs(value.left-label.left-label.width-label.width*12/80)<1,'label-to-number gap remains12rpx relative to the80rpx label')
      if(labelLeft===null){labelLeft=label.left;valueLeft=value.left;valueRight=value.left+value.width}
      assert(Math.abs(label.left-labelLeft)<1,'quote label fixed across all quotes')
      assert(Math.abs(value.left-valueLeft)<1 && Math.abs(value.left+value.width-valueRight)<1,'quote slot fixed across all quotes')
      assert(Math.abs((label.top+label.height/2)-(value.top+value.height/2))<1,'quote baseline does not move for smaller type')
      const pills=await card.$$('.watch-state'),geometry=[]
      assert.equal(pills.length,cards[i].badges.length)
      for(const pill of pills){
        const b=await rect(pill),text=await pill.$('.watch-state-label'),t=await rect(text)
        assert.equal(await text.text(),cards[i].badges[geometry.length].label)
        assert(b.left>=c.left && b.left+b.width<=c.left+c.width+1,'capsule stays inside card')
        assert(b.top>=top.top-1 && b.top+b.height<=top.top+top.height+1,'capsule fully fits before long press')
        assert(t.top>=b.top-1 && t.top+t.height<=b.top+b.height+1,'native text line box fully fits its view')
        geometry.push(b)
      }
      checks.push({card:c,name,change:cards[i].change,fontSize:await (await card.$('.watch-change')).style('font-size'),top,bottom,label,value,badges:geometry})
    }
    await app.screenshot({path:shots+'/watchlist-normal.png'})
    const many=elements[3],before=await rect(many)
    await many.longpress();await delay(150)
    const after=await rect(many),menu=await rect(await root.$('.watch-menu-popover'))
    assert(Math.abs(before.height-after.height)<1,'long press must not repair or change card layout')
    assert(Math.abs(menu.height-after.height)<1,'actions match full wrapped card height')
    assert.equal((await many.$$('.watch-state')).length,5)
    await app.screenshot({path:shots+'/watchlist-selected.png'})
    const report={passed:true,executedAtUtc:new Date().toISOString(),environment:'WeChat Developer Tools simulator; isolated quote and multi-capsule renderer fixtures',realDevice:false,productionWrites:false,storageWrites:false,screenshotDirectory:shots,checks,selection:{before,after,menu}}
    if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify(report,null,2)+'\n')
    console.log(JSON.stringify({passed:true,cards:checks.length,screenshotDirectory:shots,wrappedCardHeight:before.height}))
  } finally {
    await app.reLaunch('/pages/stock/index')
    await app.disconnect()
  }
}
run().catch(error=>{console.error(error);process.exitCode=1})
