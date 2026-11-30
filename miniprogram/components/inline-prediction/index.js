const { createPredictionPage } = require('../../pages/prediction/controller')
const { inlinePage } = require('../../utils/inline-page-component')
Component(inlinePage(createPredictionPage, 'pages/prediction/index'))
