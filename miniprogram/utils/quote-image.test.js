const assert = require('node:assert/strict')
const { createQuotePlan, paintQuote, renderQuoteImage } = require('./quote-image')
const { validateLibrary } = require('./quote-library')
const { RISK_NOTICE, RULE_NOTICE } = require('./tool-copy')
const catalogue = () => validateLibrary(require('../../server/content/quotes/library.json'))
const ctx = { font: '', measureText(text) { const size = Number((/(\d+)px/.exec(this.font) || [0, 38])[1]); return { width: [...text].length * size } } }
const calls = []
for (const name of ['fillRect','beginPath','moveTo','lineTo','quadraticCurveTo','closePath','fill','stroke','drawImage','fillText','save','restore','clip','translate','scale','ellipse']) ctx[name] = (...args) => calls.push([name, ...args])
ctx.createRadialGradient = () => ({ addColorStop() {} })
const longest = catalogue().authors.flatMap(a => a.quotes).reduce((a,b) => a.text.length > b.text.length ? a : b)
for (const cover of [false, true]) {
  const plan = createQuotePlan(longest, ctx, cover, { libraryCount: catalogue().total })
  assert.equal(plan.lines.join(''), longest.text, 'no ellipsis or omitted terminal sentence')
  assert(plan.authorTop + plan.authorSize * 1.8 <= plan.paper.y + plan.paper.height)
  calls.length = 0; paintQuote(ctx, plan, { logo: {}, banner: {}, paper: {} })
  const captions = calls.filter(x => x[0] === 'fillText').map(x => x[1])
  assert(captions.includes('—— ' + longest.author))
  assert.equal(calls.find(x => x[0] === 'fillText' && x[1] === '—— ' + longest.author)[2], plan.authorX)
  assert.equal(plan.authorX, plan.x, 'author aligns to the left of the body content area')
  assert.equal(captions.includes('源自异动助手'), !cover)
  if (!cover) {
    const bannerChars = '交易唯有自渡，务必坚定信仰'.split('')
    assert.equal(captions.slice(0, bannerChars.length).join(''), bannerChars.join(''))
    const bannerCalls = calls.filter(x => x[0] === 'fillText').slice(0, bannerChars.length)
    assert(bannerCalls[bannerCalls.length - 1][2] - bannerCalls[0][2] > 350, 'banner text is distributed across the central 60 percent')
    assert(Math.abs(bannerCalls[0][2] - (plan.banner.x + plan.banner.width * .2)) < .01)
    const last = bannerCalls[bannerCalls.length - 1]
    assert(Math.abs(last[2] + 29 - (plan.banner.x + plan.banner.width * .8)) < .01, 'canvas uses 20 percent on both sides')
  }
  assert.equal(captions.includes('语录数量 ' + catalogue().total), !cover)
  assert.equal(captions.includes(RISK_NOTICE), false)
  assert.equal(captions.includes(RULE_NOTICE), false)
  if (!cover) {
    const brand = calls.find(x => x[0] === 'fillText' && x[1] === '源自异动助手')
    assert.equal(plan.height, 1084)
    assert(brand[3] > plan.paper.y + plan.paper.height + 28 && brand[3] + 16 < plan.height - 28, 'brand retains padding below the card and around the exported image')
  }
  assert(!captions.some(x => /语录库|广告|换一句|出处/.test(x)))
}
let canvas = { getContext: () => ctx, createImage() { return { set src(value) { this.source = value; this.onload() } } } }
const platform = { createSelectorQuery: () => ({ in() { return this }, select() { return this }, fields() { return this }, exec(fn) { fn([{ node: canvas }]) } }),
  canvasToTempFilePath(options) { options.success({ tempFilePath: '/tmp/quote.png' }) } }
async function run() {
  assert.equal((await renderQuoteImage({ data: { libraryCount: 183 } }, longest, false, platform)).path, '/tmp/quote.png')
  assert(calls.some(call => call[0] === 'fillText' && call[1] === '语录数量 183'), 'saved footer uses the actual verified local count')
  for (const asset of ['banner', 'paper']) assert(calls.some(call => call[0] === 'drawImage' && call[1].source === '/assets/quote-landscape/' + asset + '.png'), 'saved image includes the same landscape artwork as the actual page')
  for (const libraryCount of [undefined, 0, -1, '1263', 1.5, 10001]) assert.throws(() => createQuotePlan(longest, ctx, false, { libraryCount }), /等待语录数量/)
  assert.equal(canvas.width, 1); assert.equal(canvas.height, 1)
  platform.canvasToTempFilePath = options => options.fail()
  await assert.rejects(renderQuoteImage({}, longest, true, platform), /图片生成失败/)
  assert.equal(canvas.width, 1)
  canvas.createImage = () => ({ set src(value) { this.onerror() } })
  await assert.rejects(renderQuoteImage({ data: { libraryCount: 20 } }, longest, false, platform), /素材读取失败/)
  console.log('quote images passed: complete longest sentence/person, clean friend cover, padded branded save, local export and failure cleanup')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
