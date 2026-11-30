const stock = require('./controller')

const { withSecondaryHost } = require('../../utils/secondary-host')
Page(withSecondaryHost(stock.createStockPage()))

module.exports = stock
