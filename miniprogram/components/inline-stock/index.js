const { createStockPage } = require('../../pages/stock/controller')
const { inlinePage } = require('../../utils/inline-page-component')
Component(inlinePage(() => createStockPage({ nativeDetail: true }), 'pages/detail/index'))
