const { createRulesPage } = require('../../pages/rules/controller')
const { inlinePage } = require('../../utils/inline-page-component')
Component(inlinePage(createRulesPage, 'pages/rules/index'))
