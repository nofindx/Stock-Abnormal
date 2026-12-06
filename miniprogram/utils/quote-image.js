// Friend covers remain sentence/person only. Saved posters add the page banner
// and current branded catalogue count, excluding ads and page controls.
const { splitLines } = require('./stock-share')
function createQuotePlan(quote, context, cover = false, metadata = {}) {
  if (!quote || !quote.id || !quote.text || !quote.author) throw new Error('请等待语录显示后重试')
  if (!cover && (!Number.isInteger(metadata.libraryCount) || metadata.libraryCount < 1 || metadata.libraryCount > 10000)) throw new Error('请等待语录数量显示后重试')
  const width = 750, height = cover ? 600 : 1084
  const fontSize = cover ? 34 : 38, lineHeight = cover ? 59 : 76
  context.font = `${fontSize}px sans-serif`
  const lines = splitLines(quote.text, cover ? 626 : 602, text => context.measureText(text).width)
  const authorSize = cover ? 28 : 29, gap = cover ? 34 : 56
  const blockHeight = lines.length * lineHeight + gap + authorSize * 1.8
  const paper = cover ? { x: 0, y: 0, width, height } : { x: 28, y: 112, width: 694, height: 842 }
  const top = paper.y + Math.max(32, (paper.height - blockHeight) / 2)
  // The source corpus limits display strings to88 chars; never omit a suffix.
  if (top + blockHeight > paper.y + paper.height - 20) throw new Error('语录排版过长，请重试')
  return { width, height, paper, font: "sans-serif", authorFont: "sans-serif", fontSize, lineHeight, lines, x: cover ? 62 : 74, top,
    author: '—— ' + quote.author, authorSize, authorX: cover ? 62 : 74, authorTop: top + lines.length * lineHeight + gap,
    banner: cover ? null : { x: 28, y: 28, width: 694, height: 72, text: '交易唯有自渡，务必坚定信仰' },
    libraryCount: metadata.libraryCount, cover }
}
function roundRect(ctx, x, y, width, height, radius) {
  ctx.beginPath(); ctx.moveTo(x + radius, y); ctx.lineTo(x + width - radius, y)
  ctx.quadraticCurveTo(x + width, y, x + width, y + radius); ctx.lineTo(x + width, y + height - radius)
  ctx.quadraticCurveTo(x + width, y + height, x + width - radius, y + height); ctx.lineTo(x + radius, y + height)
  ctx.quadraticCurveTo(x, y + height, x, y + height - radius); ctx.lineTo(x, y + radius)
  ctx.quadraticCurveTo(x, y, x + radius, y); ctx.closePath()
}
function paintQuote(ctx, plan, artwork = {}) {
  ctx.fillStyle = plan.cover ? '#FFFFFF' : '#F2F3F5'; ctx.fillRect(0, 0, plan.width, plan.height)
  const p = plan.paper
  if (!plan.cover) {
    const b = plan.banner
    ctx.save(); roundRect(ctx, b.x, b.y, b.width, b.height, 11); ctx.clip()
    ctx.drawImage(artwork.banner, b.x, b.y, b.width, b.height)
    ctx.restore()
    roundRect(ctx, b.x, b.y, b.width, b.height, 11); ctx.strokeStyle = '#E4E4E4'; ctx.lineWidth = 1; ctx.stroke()
    ctx.save(); roundRect(ctx, p.x, p.y, p.width, p.height, 20); ctx.clip()
    ctx.fillStyle = '#FFFFFF'; ctx.fillRect(p.x, p.y, p.width, p.height)
    ctx.drawImage(artwork.paper, p.x, p.y, p.width, p.height); ctx.restore()
    roundRect(ctx, p.x, p.y, p.width, p.height, 20)
    ctx.strokeStyle = '#E5E5EA'; ctx.lineWidth = 1; ctx.stroke()
  }
  ctx.textBaseline = 'top'; ctx.textAlign = 'left'
  ctx.font = `${plan.fontSize}px ${plan.font}`; ctx.fillStyle = '#202124'
  plan.lines.forEach((line, index) => ctx.fillText(line, plan.x, plan.top + index * plan.lineHeight))
  ctx.font = `${plan.authorSize}px ${plan.authorFont}`; ctx.fillStyle = '#50545B'; ctx.textAlign = 'left'
  ctx.fillText(plan.author, plan.authorX, plan.authorTop)
  if (!plan.cover) {
    ctx.textAlign = 'left'
    const name = '源自异动助手', version = '语录数量 ' + plan.libraryCount
    ctx.font = '25px sans-serif'; ctx.fillStyle = '#4B5563'
    const nameWidth = ctx.measureText(name).width, versionWidth = ctx.measureText(version).width
    ctx.font = '32px sans-serif'; const dotWidth = ctx.measureText('·').width
    const left = (plan.width - 42 - nameWidth - 24 - dotWidth - versionWidth) / 2, y = 1013
    ctx.drawImage(artwork.logo, left, y - 16, 32, 32)
    ctx.textBaseline = 'middle'; ctx.font = '25px sans-serif'; ctx.fillText(name, left + 42, y)
    ctx.font = '32px sans-serif'; ctx.fillText('·', left + 42 + nameWidth + 12, y)
    ctx.font = '25px sans-serif'; ctx.fillText(version, left + 42 + nameWidth + 24 + dotWidth, y)
  }
}
async function renderQuoteImage(page, quote, cover = false, platform = wx) {
  if (!cover) return renderPageSave(page, quote, platform)
  const metadata = { libraryCount: page && page.data && page.data.libraryCount }
  return new Promise((resolve, reject) => {
    const selector = cover ? '#quote-cover-canvas' : '#quote-save-canvas'
    try {
      platform.createSelectorQuery().in(page).select(selector).fields({ node: true }).exec(async result => {
        const canvas = result && result[0] && result[0].node
        try {
          if (!canvas) throw new Error('图片暂时无法生成，请重试')
          const context = canvas.getContext('2d'), plan = createQuotePlan(quote, context, cover, metadata)
          let artwork = {}
          if (!cover) {
            const sources = { logo: '/assets/export-brand.png', banner: '/assets/quote-landscape/banner.png', paper: '/assets/quote-landscape/paper.png' }
            const loaded = await Promise.all(Object.entries(sources).map(([key, path]) => new Promise((yes, no) => {
              const image = canvas.createImage(); image.onload = () => yes([key, image]); image.onerror = () => no(new Error('图片素材读取失败，请重试')); image.src = path
            })))
            for (const [key, image] of loaded) artwork[key] = image
          }
          canvas.width = plan.width; canvas.height = plan.height
          paintQuote(context, plan, artwork)
          platform.canvasToTempFilePath({ canvas, x: 0, y: 0, width: plan.width, height: plan.height,
            destWidth: plan.width, destHeight: plan.height, fileType: 'png',
            success: value => { canvas.width = 1; canvas.height = 1; resolve({ path: value.tempFilePath, font: 'system' }) },
            fail: () => { canvas.width = 1; canvas.height = 1; reject(new Error('图片生成失败，请重试')) } }, page)
        } catch (error) { if (canvas) { canvas.width = 1; canvas.height = 1 }; reject(error) }
      })
    } catch (_) { reject(new Error('当前微信版本暂不支持生成图片')) }
  })
}
const SAVE_STYLES = ['font-size', 'font-weight', 'font-family', 'line-height', 'letter-spacing', 'color', 'padding-left', 'padding-right', 'padding-top', 'margin-top']
const px = value => Number.parseFloat(value) || 0
function readPageSave(page, quote, platform) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error('页面布局读取失败，请重试')), 2500)
    try {
      const query = platform.createSelectorQuery().in(page), fields = { rect: true, size: true, computedStyle: SAVE_STYLES }
      for (const selector of ['.quotes-page', '.quotes-banner', '.quotes-paper', '.quotes-page-number', '.business-footer-row', '.business-footer-logo', '.business-footer-title', '.business-footer-separator', '.business-footer-library-count']) query.select(selector).fields(fields)
      for (const selector of ['.quotes-reader', '.quotes-reading', '.quotes-text', '.quotes-author']) query.selectAll(selector).fields(fields)
      query.select('#quote-save-canvas').fields({ node: true })
      query.exec(result => {
        clearTimeout(timer)
        try {
          const [surface, banner, paper, number, footer, logo, title, dot, count, readers, reading, texts, authors, node] = result || []
          const index = page.data.quoteIndex || 0
          if (!surface || !banner || !paper || !footer || !node || !node.node || !texts[index] || !authors[index]) throw Error('请等待页面显示后再保存')
          if (!page.data.quote || page.data.quote.id !== quote.id || page._quotesDisposed) throw Error('语录已切换，请重新保存')
          const padding = 28 * surface.width / 750, extra = Math.max(0, reading[index].height - readers[index].height)
          const origin = banner.top - padding, contentHeight = paper.height + extra
          const offset = n => ({ ...n, x: n.left - surface.left, y: n.top - origin })
          const footerY = paper.top - origin + contentHeight + padding
          const shiftFooter = n => n && ({ ...offset(n), y: n.top - footer.top + footerY })
          // Normalize any scroll in the active card so its complete text is saved.
          const scroll = Math.max(0, readers[index].top - reading[index].top)
          const text = offset(texts[index]), author = offset(authors[index]); text.y += scroll; author.y += scroll
          resolve({ width: surface.width, height: footerY + footer.height + padding,
            banner: offset(banner), paper: { ...offset(paper), height: contentHeight }, number: offset(number),
            text, author, logo: shiftFooter(logo), title: shiftFooter(title), dot: shiftFooter(dot), count: shiftFooter(count),
            label: `${index + 1} / ${page.data.quoteBatch.length}`, libraryCount: page.data.libraryCount, canvas: node.node })
        } catch (error) { reject(error) }
      })
    } catch (_) { clearTimeout(timer); reject(Error('页面布局读取失败，请重试')) }
  })
}
function paintNativeText(ctx, node, text, multiline = false) {
  if (!node) return
  const size = px(node['font-size']), line = px(node['line-height']) || size * 1.2, spacing = px(node['letter-spacing'])
  ctx.font = `${px(node['font-weight']) >= 600 ? 'bold' : 'normal'} ${size}px sans-serif`
  ctx.fillStyle = node.color || '#202124'; ctx.textBaseline = 'middle'; ctx.textAlign = 'left'
  const advance = char => /[\u2E80-\u9FFF\uF900-\uFAFF\u3000-\u303F\uFF01-\uFF60]/.test(char) ? size : ctx.measureText(char).width
  const lines = multiline ? splitLines(text, node.width, value => Array.from(value).reduce((sum, char) => sum + advance(char), 0) + Math.max(0, Array.from(value).length - 1) * spacing) : [text]
  lines.forEach((value, i) => {
    let x = node.x
    for (const char of Array.from(value)) { ctx.fillText(char, x, node.y + line / 2 + i * line); x += advance(char) + spacing }
  })
}
function paintPageSave(ctx, layout, quote, art) {
  ctx.fillStyle = '#F2F3F5'; ctx.fillRect(0, 0, layout.width, layout.height)
  const b = layout.banner, p = layout.paper
  for (const [box, image, radius, border] of [[b, art.banner, 11 * layout.width / 750, '#E4E4E4'], [p, art.paper, 20 * layout.width / 750, '#E5E5EA']]) {
    ctx.save(); roundRect(ctx, box.x, box.y, box.width, box.height, radius); ctx.clip(); ctx.drawImage(image, box.x, box.y, box.width, box.height); ctx.restore()
    roundRect(ctx, box.x, box.y, box.width, box.height, radius); ctx.lineWidth = layout.width / 750; ctx.strokeStyle = border; ctx.stroke()
  }
  paintNativeText(ctx, layout.number, layout.label)
  paintNativeText(ctx, layout.text, quote.text, true); paintNativeText(ctx, layout.author, '—— ' + quote.author)
  const logo = layout.logo; ctx.drawImage(art.logo, logo.x, logo.y, logo.width, logo.height)
  paintNativeText(ctx, layout.title, '源自异动助手'); paintNativeText(ctx, layout.dot, '·'); paintNativeText(ctx, layout.count, '语录数量 ' + layout.libraryCount)
}
async function renderPageSave(page, quote, platform) {
  const layout = await readPageSave(page, quote, platform), canvas = layout.canvas
  try {
    const art = {}, sources = { banner: '/assets/quote-landscape/banner.png', paper: '/assets/quote-landscape/paper.png', logo: '/assets/export-brand.png' }
    await Promise.all(Object.entries(sources).map(([key, path]) => new Promise((resolve, reject) => {
      const image = canvas.createImage(); image.onload = () => { art[key] = image; resolve() }; image.onerror = () => reject(Error('图片素材读取失败，请重试')); image.src = path
    })))
    if (!page.data.quote || page.data.quote.id !== quote.id) throw Error('语录已切换，请重新保存')
    const scale = Math.min(2, 4096 / layout.height)
    canvas.width = Math.ceil(layout.width * scale); canvas.height = Math.ceil(layout.height * scale)
    const ctx = canvas.getContext('2d'); ctx.scale(scale, scale); paintPageSave(ctx, layout, quote, art)
    return await new Promise((resolve, reject) => platform.canvasToTempFilePath({ canvas,
      width: canvas.width, height: canvas.height, destWidth: canvas.width, destHeight: canvas.height, fileType: 'png',
      success: result => resolve({ path: result.tempFilePath }), fail: () => reject(Error('图片生成失败，请重试')) }, page))
  } finally { canvas.width = 1; canvas.height = 1 }
}
module.exports = { createQuotePlan, paintQuote, renderQuoteImage, readPageSave, paintPageSave }
