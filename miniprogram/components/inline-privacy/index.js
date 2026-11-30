const { createPrivacyPage } = require('../../pages/privacy/controller')
const { inlinePage } = require('../../utils/inline-page-component')
Component(inlinePage(createPrivacyPage, 'pages/privacy/index'))
