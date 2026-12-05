const assert = require('node:assert/strict')
const { createQuotePlan, paintQuote, renderQuoteImage } = require('./quote-image')
const { validateLibrary } = require('./quote-library')
const catalogue = () => validateLibrary(require('../../server/content/quotes/library.json'))
const ctx = { font: '', measureText(text) { const size = Number.parseFloat(this.font) || 38; return { width: [...text].length * size } } }
const calls = []
for (const name of ['fillRect','beginPath','moveTo','lineTo','quadraticCurveTo','closePath','fill','stroke','drawImage','fillText','save','restore','clip','translate','scale','ellipse']) ctx[name] = (...args) => calls.push([name, ...args])
ctx.createRadialGradient = () => ({ addColorStop() {} })
const longest = catalogue().authors.flatMap(a => a.quotes).reduce((a,b) => a.text.length > b.text.length ? a : b)
for (const cover of [false, true]) {
  const plan = createQuotePlan(longest, ctx, cover, { versionLabel: 'v1.0' })
  assert.equal(plan.lines.join(''), longest.text, 'no ellipsis or omitted terminal sentence')
  assert(plan.authorTop + plan.authorSize * 1.8 <= plan.paper.y + plan.paper.height)
  calls.length = 0; paintQuote(ctx, plan, { logo: {}, banner: {}, paper: {} })
  const captions = calls.filter(x => x[0] === 'fillText').map(x => x[1])
  assert(captions.includes('／ ' + longest.author))
  assert.equal(captions.includes('源己异动阈值助手'), !cover)
  assert.equal(captions.includes('交易唯有自渡，务必坚定信仰'), !cover)
  assert.equal(captions.includes('语录 v1.0'), !cover)
  assert(!captions.some(x => /语录库|广告|换一句|出处/.test(x)))
}
let canvas = { getContext: () => ctx, createImage() { return { set src(value) { this.source = value; this.onload() } } } }
const platform = { createSelectorQuery: () => ({ in() { return this }, select() { return this }, fields() { return this }, exec(fn) { fn([{ node: canvas }]) } }),
  canvasToTempFilePath(options) { options.success({ tempFilePath: '/tmp/quote.png' }) } }
async function run() {
  assert.equal((await renderQuoteImage({ data: { libraryVersionLabel: 'v9.3' } }, longest, false, platform)).path, '/tmp/quote.png')
  assert(calls.some(call => call[0] === 'fillText' && call[1] === '语录 v9.3'), 'saved footer uses the actual current version, not a fixed1.0')
  for (const asset of ['banner', 'paper']) assert(calls.some(call => call[0] === 'drawImage' && call[1].source === '/assets/quote-landscape/' + asset + '.png'), 'saved image includes the same landscape artwork as the actual page')
  assert.throws(() => createQuotePlan(longest, ctx, false), /等待语录版本/)
  assert.equal(canvas.width, 1); assert.equal(canvas.height, 1)
  platform.canvasToTempFilePath = options => options.fail()
  await assert.rejects(renderQuoteImage({}, longest, true, platform), /图片生成失败/)
  assert.equal(canvas.width, 1)
  canvas.createImage = () => ({ set src(value) { this.onerror() } })
  await assert.rejects(renderQuoteImage({ data: { libraryVersionLabel: 'v1.0' } }, longest, false, platform), /素材读取失败/)
  console.log('quote images passed: complete longest sentence/person, clean friend cover, padded branded save, local export and failure cleanup')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
