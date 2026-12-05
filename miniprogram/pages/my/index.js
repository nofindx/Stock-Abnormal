const { withSecondaryHost } = require('../../utils/secondary-host')
const release = require('../../release-info')
const { openDocument } = require('../../utils/document-navigation')
const { contentStyle } = require('../../utils/page-layout')
Page(withSecondaryHost({
  data: { appVersionLabel: 'v' + release.miniProgramVersion, showAppVersion: true, showBusinessEntries: false },
  openDocument,
  onLoad() { this.setData({ pageLayoutStyle: contentStyle() }) },
  onResize() { this.setData({ pageLayoutStyle: contentStyle() }) },
  onShow() { const menu = this.getTabBar && this.getTabBar(); if (menu) menu.setData({ selected: 2, hide: false }) }
}))
