// Same menu component for native tab roots and all secondary pages.
const { openMainPage } = require('../utils/page-navigation')
Component({
  properties: { selected: { type: Number, value: 0 }, hide: { type: Boolean, value: false } },
  data: { navigating: false, list: [
    { pagePath: 'pages/stock/index', text: '首页', iconPath: '/assets/home.png', selectedIconPath: '/assets/home-active.png' },
    { pagePath: 'pages/quotes/index', text: '语录', iconPath: '/assets/quotes.png', selectedIconPath: '/assets/quotes-active.png' },
    { pagePath: 'pages/my/index', text: '我的', iconPath: '/assets/my.png', selectedIconPath: '/assets/my-active.png' }
  ] },
  pageLifetimes: {
    show() {
      const stack = typeof getCurrentPages === 'function' ? getCurrentPages() : []
      const root = stack[0] && stack[0].route
      this.setData({ navigating: false, selected: this.data.list.findIndex(item => item.pagePath === root) })
    }
  },
  methods: {
    switchTab(event) {
      const item = this.data.list[Number(event.currentTarget.dataset.index)]
      if (!item || this.data.navigating) return Promise.resolve(false)
      this.setData({ navigating: true })
      return openMainPage(item.pagePath).finally(() => this.setData({ navigating: false }))
    }
  }
})
