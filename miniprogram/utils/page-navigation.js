const HOME_PAGE = 'pages/stock/index'
const MAIN_PAGES = [HOME_PAGE, 'pages/quotes/index', 'pages/my/index']
const BUSINESS_PAGES = ['pages/monitor/index', 'pages/prediction/index']
const secondary = require('./secondary-host')

function pages() { return secondary.logicalPages() || (typeof getCurrentPages === 'function' ? getCurrentPages() : []) }
function navigate(method, options, message = '页面打开失败，请重试') {
  if (method === 'navigateTo') { const opened = secondary.open(options.url); if (opened) return opened }
  if (method === 'navigateBack') { const popped = secondary.pop(options.delta || 1); if (popped) return popped }
  return new Promise(resolve => {
    try {
      wx[method]({ ...options, success: () => resolve(true), fail: () => {
        wx.showToast({ title: message, icon: 'none' }); resolve(false)
      } })
    } catch (_) { wx.showToast({ title: message, icon: 'none' }); resolve(false) }
  })
}
function openMainPage(route) {
  if (!MAIN_PAGES.includes(route)) return Promise.resolve(false)
  const root = secondary.currentHost()
  const current = root || pages().slice(-1)[0]
  if (current && current.route === route) {
    if (root && root.dismissSearch) root.dismissSearch()
    secondary.clear(root)
    if (root && root._secondaryRootShow) root._secondaryRootShow.call(root)
    return Promise.resolve(true)
  }
  // Switching a main tab closes its inline stack. Header Back pops only the
  // active secondary screen so its source controller and scroll view survive.
  return navigate('switchTab', { url: '/' + route }).then(ok => { if (ok) secondary.clear(root); return ok })
}
function openBusinessPage(eventOrRoute) {
  const route = eventOrRoute && eventOrRoute.currentTarget ? eventOrRoute.currentTarget.dataset.page : eventOrRoute
  if (!BUSINESS_PAGES.includes(route)) return Promise.resolve(false)
  const stack = pages(), current = stack[stack.length - 1]
  if (current && current.route === route) return Promise.resolve(true)
  const existing = stack.findIndex(page => page.route === route)
  if (existing >= 0) return navigate('navigateBack', { delta: stack.length - 1 - existing }, '返回失败，请重试')
  if (current && current._openingBusinessPage) return current._openingBusinessPage
  const request = navigate('navigateTo', { url: '/' + route })
  if (current) {
    current._openingBusinessPage = request
    request.finally(() => { if (current._openingBusinessPage === request) current._openingBusinessPage = null })
  }
  return request
}
function backToPrevious() {
  return pages().length > 1
    ? navigate('navigateBack', { delta: 1 }, '返回失败，请重试')
    : openMainPage(HOME_PAGE)
}
module.exports = { HOME_PAGE, MAIN_PAGES, BUSINESS_PAGES, pages, navigate, openMainPage, openBusinessPage, backToPrevious }
