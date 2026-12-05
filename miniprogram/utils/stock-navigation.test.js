const assert = require('node:assert/strict')
const { HOME_PAGE, openStockDetail, backToStockSource } = require('./stock-navigation')
const { openDocument } = require('./document-navigation')
const { openMainPage, openBusinessPage } = require('./page-navigation')
let stack = [], calls = [], failed = false
const toasts = [], roots = Object.fromEntries(['stock', 'quotes', 'rules', 'my'].map(name => ['pages/' + name + '/index', { route: 'pages/' + name + '/index', data: {} }]))
global.getCurrentPages = () => stack
global.wx = {
  navigateTo(o) { perform('push', o, () => stack.push({ route: o.url.slice(1).split('?')[0], data: {} })) },
  navigateBack(o) { perform('back', o, () => stack.splice(stack.length - o.delta)) },
  switchTab(o) { perform('tab', o, () => { stack = [roots[o.url.slice(1)]] }) },
  showToast(o) { toasts.push(o.title) }
}
function perform(kind, o, mutate) {
  calls.push([kind, o.url || o.delta])
  if (failed) o.fail(); else Promise.resolve().then(() => { mutate(); o.success() })
}
async function run() {
  for (const route of [HOME_PAGE, 'pages/quotes/index', 'pages/my/index']) {
    await openMainPage(route)
    assert.deepEqual(stack.map(p => p.route), [route], 'each main destination is a native root without a back arrow')
  }
  await openMainPage(HOME_PAGE)
  const beforeSame = calls.length
  await openMainPage(HOME_PAGE)
  assert.equal(calls.length, beforeSame)
  for (const source of [HOME_PAGE, 'pages/monitor/index', 'pages/prediction/index']) {
    stack = [roots[HOME_PAGE]]
    if (source !== HOME_PAGE) await openBusinessPage(source)
    const sourcePage = stack.at(-1)
    sourcePage.data.items = [{ ts_code: '600825.SH' }]
    const before = calls.length
    const open = openStockDetail({ ts_code: '600825.SH' })
    assert.equal(openStockDetail({ ts_code: '600825.SH' }), open, 'duplicate tap joins the opening detail')
    await open
    assert.equal(calls[before][1], '/pages/detail/index?ts_code=600825.SH')
    assert.equal(stack.at(-2), sourcePage)
    const detail = stack.at(-1)
    detail.chooseStock = stock => { detail.data.selected = stock; return stock }
    await openStockDetail({ ts_code: '301391.SZ' })
    assert.equal(detail.data.selected.ts_code, '301391.SZ', 'reselecting inside detail never stacks another detail')
    failed = true
    assert.equal(await backToStockSource(detail), false)
    assert.equal(stack.at(-1), detail, 'failed back retains current detail')
    failed = false
    await backToStockSource(detail)
    assert.equal(stack.at(-1), sourcePage)
    assert.deepEqual(sourcePage.data.items, [{ ts_code: '600825.SH' }])
    for (const kind of ['privacy', 'user']) {
      await openDocument(kind)
      assert.equal(stack.at(-2), sourcePage)
      await backToStockSource()
    }
    if (source !== HOME_PAGE) {
      const count = calls.length
      await openBusinessPage(source)
      assert.equal(calls.length, count, 'same footer link must not stack its own page')
      await openStockDetail({ ts_code: '600825.SH' })
      await openBusinessPage(source)
      assert.equal(stack.at(-1), sourcePage, 'footer returns to existing source without duplicating it')
    }
  }
  const before = calls.length
  for (const result of [openStockDetail({ ts_code: '../bad' }), openBusinessPage('pages/my/index'), openMainPage('../bad'), openDocument('invalid')]) assert.equal(await result, false)
  assert.equal(calls.length, before)
  failed = true; assert.equal(await openDocument('privacy'), false); failed = false
  const ruleSource = stack.at(-1)
  await openDocument('rules')
  assert.equal(stack.at(-1).route, 'pages/rules/index', 'rules is a secondary destination')
  await backToStockSource()
  assert.equal(stack.at(-1), ruleSource, 'rules restores its actual source')
  stack = [{ route: 'pages/detail/index', data: {} }]
  await backToStockSource()
  assert.equal(stack[0], roots[HOME_PAGE], 'cold detail has an explicit Home recovery')
  assert(toasts.length >= 3)
  console.log('navigation tests passed: native tab roots, all detail sources, duplicate prevention, real source retention, footer recovery, protocol return, failures')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
