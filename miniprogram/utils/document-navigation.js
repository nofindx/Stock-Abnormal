const { navigate } = require('./page-navigation')
function openDocument(eventOrKind) {
  const kind = eventOrKind && eventOrKind.currentTarget ? eventOrKind.currentTarget.dataset.document : eventOrKind
  const routes = { rules: '/pages/rules/index', privacy: '/pages/privacy/index?kind=privacy', user: '/pages/privacy/index?kind=user' }
  if (!routes[kind]) return Promise.resolve(false)
  return navigate('navigateTo', { url: routes[kind] })
}
module.exports = { openDocument }
