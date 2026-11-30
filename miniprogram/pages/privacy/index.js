const { createPrivacyPage } = require('./controller')
const { legacyEntry } = require('../../utils/secondary-host')
Page(legacyEntry(createPrivacyPage(), 'pages/privacy/index'))
