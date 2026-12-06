// Friend covers remain sentence/person only. Saved posters add the page banner
// and current branded catalogue count, excluding ads and page controls.
const { splitLines } = require('./stock-share')
const { ensureQuoteFonts, currentQuoteFonts } = require('./quote-fonts')
function createQuotePlan(quote, context, cover = false, metadata = {}) {
  if (!quote || !quote.id || !quote.text || !quote.author) throw new Error('请等待语录显示后重试')
  if (!cover && (!Number.isInteger(metadata.libraryCount) || metadata.libraryCount < 1 || metadata.libraryCount > 10000)) throw new Error('请等待语录数量显示后重试')
  const width = 750, height = cover ? 600 : 1084
  const fontSize = cover ? 34 : 38, lineHeight = cover ? 59 : 76
  const fonts = metadata.fonts || currentQuoteFonts()
  context.font = `${fontSize}px ${fonts.banner}, ${fonts.body}, serif`
  const lines = splitLines(quote.text, cover ? 626 : 602, text => context.measureText(text).width)
  const authorSize = cover ? 28 : 29, gap = cover ? 34 : 56
  const blockHeight = lines.length * lineHeight + gap + authorSize * 1.8
  const paper = cover ? { x: 0, y: 0, width, height } : { x: 28, y: 112, width: 694, height: 842 }
  const top = paper.y + Math.max(32, (paper.height - blockHeight) / 2)
  // The source corpus limits display strings to88 chars; never omit a suffix.
  if (top + blockHeight > paper.y + paper.height - 20) throw new Error('语录排版过长，请重试')
  return { width, height, paper, font: fonts.banner + ", " + fonts.body + ", serif", authorFont: fonts.body + ", serif", bannerFont: fonts.banner + ", serif", fontKey: fonts.key, fontSize, lineHeight, lines, x: cover ? 62 : 74, top,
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
function drawSpacedText(ctx, text, left, centerY, width) {
  const chars = Array.from(text)
  if (!chars.length) return
  const widths = chars.map(char => ctx.measureText(char).width)
  const gap = chars.length > 1 ? Math.max(0, (width - widths.reduce((sum, value) => sum + value, 0)) / (chars.length - 1)) : 0
  let x = left
  chars.forEach((char, index) => {
    ctx.fillText(char, x, centerY)
    x += widths[index] + gap
  })
}
function paintQuote(ctx, plan, artwork = {}) {
  ctx.fillStyle = plan.cover ? '#FFFFFF' : '#F2F3F5'; ctx.fillRect(0, 0, plan.width, plan.height)
  const p = plan.paper
  if (!plan.cover) {
    const b = plan.banner
    ctx.save(); roundRect(ctx, b.x, b.y, b.width, b.height, 11); ctx.clip()
    ctx.drawImage(artwork.banner, b.x, b.y, b.width, b.height)
    ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillStyle = '#B9342C'; ctx.font = `400 29px ${plan.bannerFont}`
    ctx.shadowColor = 'rgba(255,255,255,.9)'; ctx.shadowOffsetX = 1; ctx.shadowOffsetY = 2
    drawSpacedText(ctx, b.text, b.x + b.width * .2, b.y + b.height / 2, b.width * .6); ctx.restore()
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
  const fonts = await ensureQuoteFonts(page && page.data && page.data.libraryVersion || '', platform)
  if (page && typeof page.applyQuoteFonts === 'function') page.applyQuoteFonts(fonts)
  const metadata = { libraryCount: page && page.data && page.data.libraryCount, fonts }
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
            success: value => { canvas.width = 1; canvas.height = 1; resolve({ path: value.tempFilePath, fontKey: plan.fontKey }) },
            fail: () => { canvas.width = 1; canvas.height = 1; reject(new Error('图片生成失败，请重试')) } }, page)
        } catch (error) { if (canvas) { canvas.width = 1; canvas.height = 1 }; reject(error) }
      })
    } catch (_) { reject(new Error('当前微信版本暂不支持生成图片')) }
  })
}
module.exports = { createQuotePlan, paintQuote, renderQuoteImage, drawSpacedText }
