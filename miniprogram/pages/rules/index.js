const { withSecondaryHost } = require('../../utils/secondary-host')
Page(withSecondaryHost({
  data: { showBusinessEntries: false },
  onShow() { const menu = this.getTabBar && this.getTabBar(); if (menu) menu.setData({ selected: 1, hide: false }) }
}))
