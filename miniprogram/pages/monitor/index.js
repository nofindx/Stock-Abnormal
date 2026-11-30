const controller = require('./controller')
const { legacyEntry } = require('../../utils/secondary-host')
Page(legacyEntry(controller.createMonitorPage(), 'pages/monitor/index'))
module.exports = controller
