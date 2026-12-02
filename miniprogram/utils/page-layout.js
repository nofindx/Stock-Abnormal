function contentStyle() {
  const info = typeof wx.getWindowInfo === 'function' ? wx.getWindowInfo() : {}
  const menu = typeof wx.getMenuButtonBoundingClientRect === 'function' ? wx.getMenuButtonBoundingClientRect() : null
  const status = Number(info.statusBarHeight) || 0
  const bar = menu && menu.height > 0 && menu.top >= status
    ? Math.max(44, (menu.top - status) * 2 + menu.height) : 44
  return `--page-header-height:${status + bar}px;`
}
module.exports = { contentStyle }
