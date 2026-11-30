const controller = require('./controller')
const { legacyEntry } = require('../../utils/secondary-host')
Page(legacyEntry(controller.createPredictionPage(), 'pages/prediction/index'))
module.exports = controller
