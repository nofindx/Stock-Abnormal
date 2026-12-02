const { createRulesPage } = require('./controller')
const { legacyEntry } = require('../../utils/secondary-host')
Page(legacyEntry(createRulesPage(), 'pages/rules/index'))
