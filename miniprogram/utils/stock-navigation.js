const { stockCode } = require('./share-entry')
const { HOME_PAGE, pages, navigate, backToPrevious } = require('./page-navigation')
function openStockDetail(stock) {
  const code = stockCode(stock && stock.ts_code)
  if (!code) return Promise.resolve(false)
  const current = pages().slice(-1)[0]
  if (current && current.route === 'pages/detail/index') return typeof current.chooseStock === 'function' ? current.chooseStock({ ...stock, ts_code: code }) : Promise.resolve(true)
  if (current && current._openingStock) return current._openingStock
  const request = navigate('navigateTo', { url: '/pages/detail/index?ts_code=' + encodeURIComponent(code)
    + (stock.fromShare ? '&from=stock_share' : '') })
  if (current) {
    current._openingStock = request
    request.finally(() => { if (current._openingStock === request) current._openingStock = null })
  }
  return request
}
function backToStockSource() { return backToPrevious() }
module.exports = { HOME_PAGE, openStockDetail, backToStockSource }
