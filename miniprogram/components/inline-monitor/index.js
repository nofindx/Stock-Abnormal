const { createMonitorPage } = require('../../pages/monitor/controller')
const { inlinePage } = require('../../utils/inline-page-component')
Component(inlinePage(createMonitorPage, 'pages/monitor/index'))
