const { withSecondaryHost } = require('../../utils/secondary-host')
const release = require('../../release-info')
const { openDocument } = require('../../utils/document-navigation')
Page(withSecondaryHost({
  data: { version: release.miniProgramVersion, showBusinessEntries: false },
  openDocument,
  onShow() { const menu = this.getTabBar && this.getTabBar(); if (menu) menu.setData({ selected: 2, hide: false }) }
}))
