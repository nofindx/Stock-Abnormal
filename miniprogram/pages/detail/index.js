const { createStockPage } = require('../stock/controller')
const { legacyEntry } = require('../../utils/secondary-host')
Page(legacyEntry(createStockPage({ nativeDetail: true }), 'pages/detail/index'))
