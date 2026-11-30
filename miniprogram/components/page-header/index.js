Component({
  properties: { title: String, back: { type: Boolean, value: false } },
  data: { statusHeight: 0, barHeight: 44 },
  lifetimes: { attached() { this.measure() } },
  pageLifetimes: { resize() { this.measure() } },
  methods: {
    measure() {
      const window = typeof wx.getWindowInfo === 'function' ? wx.getWindowInfo() : {}
      const menu = typeof wx.getMenuButtonBoundingClientRect === 'function' ? wx.getMenuButtonBoundingClientRect() : null
      const statusHeight = Number(window.statusBarHeight) || 0
      const barHeight = menu && menu.height > 0 && menu.top >= statusHeight ? Math.max(44, (menu.top - statusHeight) * 2 + menu.height) : 44
      this.setData({ statusHeight, barHeight })
    },
    back() { this.triggerEvent('back') }
  }
})
