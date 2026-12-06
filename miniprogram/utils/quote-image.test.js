const assert = require('node:assert/strict')
const { createQuotePlan, paintQuote, renderQuoteImage } = require('./quote-image')
const raw = require('../../server/content/quotes/library.json'), names = new Map(raw.people.map(p => [p.id,p.name]))
const quote = raw.quotes.map(q => ({...q, author:names.get(q.personId)})).reduce((a,b)=>a.text.length>b.text.length?a:b)
const calls=[];const ctx={font:'',measureText(t){return {width:Array.from(t).length*Number(/(\d+)px/.exec(this.font||'38px')[1])}}};for(const n of ['fillRect','beginPath','moveTo','lineTo','quadraticCurveTo','closePath','fill','stroke','drawImage','fillText','save','restore','clip'])ctx[n]=(...a)=>calls.push([n,...a])
for(const cover of [false,true]){const plan=createQuotePlan(quote,ctx,cover,{libraryCount:1262});assert.equal(plan.lines.join(''),quote.text);assert(plan.authorTop+plan.authorSize*1.8<=plan.paper.y+plan.paper.height);calls.length=0;paintQuote(ctx,plan,{logo:{},banner:{},paper:{}});assert(calls.some(x=>x[0]==='fillText'&&x[1]==='—— '+quote.author))}
const canvas={getContext:()=>ctx,createImage(){return {set src(v){this.source=v;this.onload()}}}};const platform={createSelectorQuery:()=>({in(){return this},select(){return this},fields(){return this},exec(fn){fn([{node:canvas}])}}),canvasToTempFilePath(o){o.success({tempFilePath:'/tmp/q.png'})}}
async function run() {
  assert.equal((await renderQuoteImage({data:{libraryCount:1262}},quote,true,platform)).path,'/tmp/q.png')
  const { readPageSave, paintPageSave } = require('./quote-image')
  const box = (left, top, width, height, size = 12) => ({ left, top, width, height, color:'#202124', 'font-size':size+'px', 'font-weight':'400', 'line-height':size*1.85+'px', 'letter-spacing':'1px' })
  const glyph = box(37, 220, 316, 160, 18), author = box(37, 398, 316, 27, 14.5)
  const rows = [box(0,90,390,680),box(14,113,362,37),box(14,156,362,332),box(180,180,30,18,13),box(14,715,362,33),
    box(93,722,16,16),box(114,722,99,18,12.5),box(219,722,8,18,16),box(233,722,100,18,12.5),
    [box(-376,200,362,288),box(14,200,362,288)], [box(-376,170,362,318),box(14,170,362,318)],
    [box(-350,220,316,160,18),glyph],[box(-350,398,316,27,14.5),author],{node:canvas}]
  let selected = [], failExport = false, badImage = false
  const native = {createSelectorQuery(){selected=[];return {in(){return this},select(s){selected.push(s);return this},selectAll(s){selected.push(s);return this},fields(){return this},exec(fn){fn(rows)}}},
    canvasToTempFilePath(o){failExport ? o.fail() : o.success({tempFilePath:'/tmp/native-save.png'})}}
  ctx.scale=(...args)=>calls.push(['scale',...args])
  canvas.createImage=()=>({set src(path){this.source=path;badImage?this.onerror():this.onload()}})
  const page={data:{quote,quoteIndex:1,quoteBatch:[{id:'other'},quote],libraryCount:1262}}
  const layout=await readPageSave(page,quote,native)
  assert.equal(layout.text.left,glyph.left,'save reads the active swiper item, never the previous card')
  assert.equal(layout.label,'2 / 2')
  assert.equal(layout.paper.height,362,'complete scrolled card extends output')
  assert.equal(layout.text.y,151.56,'active card scroll is normalized to its complete text')
  assert.equal(layout.logo.width,16,'original native Logo dimensions are retained')
  calls.length=0;paintPageSave(ctx,layout,quote,{banner:{source:'banner'},paper:{source:'paper'},logo:{source:'logo'}})
  assert(calls.some(x=>x[0]==='fillText'&&x[1]==='2'))
  assert(!calls.some(x=>x[0]==='fillText'&&x[3]>=layout.banner.y&&x[3]<=layout.banner.y+layout.banner.height),'fixed banner is copied, never painted twice')
  assert.equal((await renderQuoteImage(page,quote,false,native)).path,'/tmp/native-save.png')
  assert(selected.includes('.quotes-text') && selected.includes('.business-footer-logo'))
  assert.equal(canvas.width,1);assert.equal(canvas.height,1)
  badImage=true;await assert.rejects(renderQuoteImage(page,quote,false,native),/素材读取失败/);badImage=false
  failExport=true;await assert.rejects(renderQuoteImage(page,quote,false,native),/图片生成失败/);failExport=false
  page.data.quote={id:'changed'};await assert.rejects(readPageSave(page,quote,native),/语录已切换/)
  console.log('quote image tests passed: system font, complete cover; active native geometry/scroll, original Logo, local fixed banner, stale save/error cleanup')
}
run().catch(e=>{console.error(e);process.exitCode=1})
