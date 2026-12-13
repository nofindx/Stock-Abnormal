// Native local preview only. Album writes are mocked; no production/storage writes.
const assert = require('node:assert/strict'), fs = require('node:fs')
const auto = require('miniprogram-automator')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
async function run() {
  const app = await auto.connect({ wsEndpoint: process.env.STOCK_NATIVE_WS || 'ws://127.0.0.1:9423' })
  const out = process.argv[2] || '/tmp/stock310-final/native'
  fs.mkdirSync(out, { recursive: true })
  const rect = async element => ({ ...await element.offset(), ...await element.size() })
  let homePage, homeState
  async function openQuotes() {
    await app.callWxMethod('reLaunch', { url: '/pages/quotes/index' }); await delay(500)
    app.pageMap.clear(); return app.currentPage()
  }
  try {
    let page = await openQuotes()
    assert.equal(page.path, 'pages/quotes/index')
    assert.equal(await (await page.$('.business-footer-title')).text(), '源自异动助手')
    assert.match(await page.data('libraryVersion'), /^\d+\.\d+\.\d+$/)
    assert.equal(await (await page.$('.business-footer-library-count')).text(), '语录数量 ' + await page.data('libraryCount'))
    assert.equal(await page.$('picker'), null)
    assert.equal(await page.$('.business-footer-disclaimer'), null, 'quotes page has no disclaimer')
    const paper = await rect(await page.$('.quotes-paper')), hint = await rect(await page.$('.quotes-refresh-hint')), actions = await rect(await page.$('.quotes-actions'))
    assert.equal(await (await page.$('.quotes-paper')).style('background-color'), 'rgb(255, 255, 255)')
    assert.equal(await (await page.$('.quotes-banner')).style('background-color'), 'rgb(255, 255, 255)')
    assert.equal(await page.$('.quotes-banner-copy'), null, 'fixed banner copy is local raster; no font loading')
    assert.equal((await page.$$('.quotes-landscape')).length, 2)
    const brand = await rect(await page.$('.business-footer-brand'))
    assert.equal((await (await page.$('.quotes-ad-frame')).size()).height, 0)
    assert(hint.top >= paper.top + paper.height && hint.height > 0, 'refresh hint sits immediately below the quote card')
    assert(actions.top >= hint.top + hint.height, 'share/save actions follow the refresh hint')
    assert(Math.abs(actions.width - paper.width) < 1)
    const buttonNodes = await page.$$('.quote-action'), buttons = []
    for (const element of buttonNodes) buttons.push(await rect(element))
    assert.equal(buttons.length, 2)
    assert(buttons.every(b => Math.abs(b.top - buttons[0].top) < 1 && Math.abs(b.width - buttons[0].width) < 1))
    assert(brand.top > actions.top + actions.height)
    const quote = await page.data('quote'), quoteBatch = await page.data('quoteBatch'), quoteIndex = await page.data('quoteIndex')
    assert(quote.text.endsWith('。'))
    await app.screenshot({ path: out + '/quotes-default.png' })
    await app.evaluate(() => { const p=getCurrentPages().slice(-1)[0]; delete p._previewCover; delete p._previewCoverError; delete p._quotePreviewSavedPath; p.ensureQuoteCover().then(value=>{p._previewCover=value}).catch(error=>{p._previewCoverError=String(error)}); return true })
    let cover
    for(let n=0;n<80;n++){cover=await app.evaluate(()=>getCurrentPages().slice(-1)[0]._previewCover || null);if(cover)break;await delay(100)}
    assert(cover && cover.path, JSON.stringify(await app.evaluate(()=>getCurrentPages().slice(-1)[0]._previewCoverError || 'no cover'))) 
    const metadata = await page.callMethod('onShareAppMessage')
    assert.equal(metadata.title, ''); assert(metadata.path.includes(quote.id)); assert(metadata.imageUrl || metadata.promise)
    await app.evaluate(() => {
      const p = getCurrentPages().slice(-1)[0]
      wx.__quotePreviewOriginalSave = wx.saveImageToPhotosAlbum
      wx.saveImageToPhotosAlbum = options => { p._quotePreviewSavedPath = options.filePath; options.success({}) }
      return true
    })
    await page.callMethod('saveQuoteImage')
    let poster
    for(let n=0;n<80;n++){poster=await app.evaluate(()=>getCurrentPages().slice(-1)[0]._quotePreviewSavedPath || '');if(poster)break;await delay(100)}
    assert(poster, 'exported local poster without actual album write')
    fs.writeFileSync(out + '/friend-cover.png', Buffer.from(await app.evaluate(path => wx.getFileSystemManager().readFileSync(path, 'base64'), cover.path), 'base64'))
    fs.writeFileSync(out + '/saved-poster.png', Buffer.from(await app.evaluate(path => wx.getFileSystemManager().readFileSync(path, 'base64'), poster), 'base64'))
    const variants = []
    for (const length of ['longest','shortest']) {
      const raw = require('../../../server/content/quotes/library.json'), people = new Map(raw.people.map(p => [p.id,p.name])), items = raw.quotes.map(q => ({ id:q.id,text:q.text,author:people.get(q.personId) }))
      const q = items.reduce((a,b) => length === 'longest' ? (a.text.length > b.text.length ? a : b) : (a.text.length < b.text.length ? a : b))
      await page.setData({ quote:q, quoteBatch:[q], quoteIndex:0 }); await delay(100)
      const text = await rect(await page.$('.quotes-text')), person = await rect(await page.$('.quotes-author'))
      assert(person.top >= text.top + text.height)
      await app.screenshot({ path: out + '/quotes-' + length + '.png' })
      await app.evaluate(() => { delete getCurrentPages().slice(-1)[0]._quotePreviewSavedPath; return true })
      await page.callMethod('saveQuoteImage')
      let path
      for(let n=0;n<80;n++){path=await app.evaluate(()=>getCurrentPages().slice(-1)[0]._quotePreviewSavedPath||'');if(path)break;await delay(75)}
      assert(path,'variant export succeeded')
      fs.writeFileSync(out+'/'+length+'-saved.png',Buffer.from(await app.evaluate(p=>wx.getFileSystemManager().readFileSync(p,'base64'),path),'base64'))
      variants.push({ length, chars:q.text.length,text,person })
    }
    await page.setData({ quote, quoteBatch, quoteIndex, showQuoteAdPlaceholder:true }); await delay(100)
    const ad = await rect(await page.$('.quotes-ad-frame')), withAd = await rect(await page.$('.quotes-paper'))
    const brandWithAd = await rect(await page.$('.business-footer-brand'))
    assert(ad.height > 0); assert(withAd.height < paper.height + 1)
    assert(Math.abs(brand.top - brandWithAd.top) < 1, 'future ad reserve never pushes the fixed brand out of one screen')
    await app.screenshot({ path: out + '/quotes-ad-preview.png' })
    await page.setData({ showQuoteAdPlaceholder:false, quote })
    await app.callWxMethod('switchTab', { url:'/pages/my/index' }); await delay(400)
    app.pageMap.clear(); const my = await app.currentPage(), myBrand = await rect(await my.$('.business-footer-brand'))
    assert(Math.abs(myBrand.top - brand.top) < 1, 'short My and Quotes brand baseline matches')
    assert.equal(await my.$('.my-version'), null)
    assert.equal(await (await my.$('.business-footer-app-version')).text(), '版本 v' + require('../../release-info').miniProgramVersion)
    assert.equal(await my.$('.business-footer-library-count'), null)
    await app.screenshot({ path: out + '/my-default.png' })
    await app.callWxMethod('switchTab', { url: '/pages/stock/index' }); await delay(2000)
    app.pageMap.clear(); homePage = await app.currentPage()
    homeState = {}
    for (const key of ['watchlistItems','detail','detailError','detailLoading','selected','query','suggestions','searchFocused']) homeState[key] = await homePage.data(key)
    await homePage.setData({ watchlistItems: [], detail: null, detailError: '', detailLoading: false, selected: null, query: '', suggestions: [], searchFocused: false }); await delay(150)
    const homeGuide = await rect(await homePage.$('.guide-card')), homeSearch = await rect(await homePage.$('.search-box'))
    const homeBrand = await rect(await homePage.$('.business-footer-brand'))
    assert.equal((await homePage.$$('.market-artwork')).length, 2)
    assert.equal(await homePage.$('.business-footer-library-count'), null)
    assert.equal(await homePage.$('.business-footer-app-version'), null)
    assert(Math.abs(homeGuide.top - paper.top) < 2 && Math.abs(homeGuide.height - paper.height) < 2, 'Home and Quotes keep matching guide/card geometry')
    assert(Math.abs(homeBrand.top - brand.top) < 1, 'Home brand baseline matches Quotes/My')
    await app.screenshot({ path: out + '/home-default.png' })
    await homePage.setData(homeState); homeState = null
    page = await openQuotes(); assert.equal((await page.data('quote')).id, quote.id)
    await app.screenshot({ path: out + '/quotes-default.png' })
    await app.evaluate(() => { if (wx.__quotePreviewOriginalSave) { wx.saveImageToPhotosAlbum = wx.__quotePreviewOriginalSave; delete wx.__quotePreviewOriginalSave }; return true })
    const result = { passed:true, executedAtUtc:new Date().toISOString(), release:require('../../release-info'), environment:'WeChat Developer Tools native WXML',realDevice:false,productionWrites:false,publicQuoteCacheMayUpdate:true,actualAlbumWrites:false,
      libraryCount:await page.data('libraryCount'),libraryVersion:await page.data('libraryVersion'),paper,hint,actions,buttons,brand,myBrand,homeGuide,homeSearch,homeBrand,ad,withAd,brandWithAd,variants,coverPath:cover.path,posterPath:poster,screenshotDirectory:out }
    fs.writeFileSync(out+'/native-check.json',JSON.stringify(result,null,2)+'\n');console.log(JSON.stringify(result))
  } finally {
    if (homeState && homePage) await homePage.setData(homeState).catch(() => {})
    await app.evaluate(() => { if (wx.__quotePreviewOriginalSave) { wx.saveImageToPhotosAlbum = wx.__quotePreviewOriginalSave; delete wx.__quotePreviewOriginalSave }; return true }).catch(() => {})
    await app.disconnect()
  }
}
run().catch(error => { console.error(error); process.exitCode=1 })
