const secondary = require('./secondary-host')
const { contentStyle } = require('./page-layout')
// Adapt an existing page controller to an isolated component. The same WXML,
// WXSS, quote/auth code and simulated inputs remain authoritative.
function inlinePage(createPage, route) {
  const definition = createPage()
  const methods = {}
  for (const key of Object.keys(definition)) if (typeof definition[key] === 'function') methods[key] = definition[key]
  return {
    options: { styleIsolation: 'apply-shared' },
    properties: { entryId: String, entryOptions: { type: Object, value: {} }, active: { type: Boolean, value: false } },
    data: { ...definition.data, inlineComponent: true, pullRefreshing: false },
    observers: {
      active(value) {
        if (!this._secondaryMounted) return
        const active = Boolean(value)
        // Logical navigation invalidates pending user actions even if the user
        // returns before a response. Native video hide/show does not change it.
        if (active !== this._inlineActive) {
          this._inlineActive = active
          this._inlineActivityVersion++
        }
        active ? this._secondaryShow() : this._secondaryHide()
      }
    },
    lifetimes: {
      attached() {
        this.setData({ pageLayoutStyle: contentStyle() })
        this.route = route; this._inlineComponent = true
        this._inlineActive = Boolean(this.properties.active)
        this._inlineActivityVersion = 0
        this._secondaryRoot = secondary.registerController(this.properties.entryId, this)
        this._secondaryMounted = true
        if (definition.onLoad) definition.onLoad.call(this, this.properties.entryOptions || {})
        if (this.properties.active) this._secondaryShow()
      },
      detached() {
        this._secondaryHide(); this._secondaryMounted = false
        if (definition.onUnload) definition.onUnload.call(this)
        secondary.removeController(this._secondaryRoot, this.properties.entryId)
      }
    },
    methods: {
      ...methods,
      _secondaryShow() {
        if (this._secondaryShown) return
        this._secondaryShown = true
        if (definition.onShow) return definition.onShow.call(this)
      },
      _secondaryHide() {
        if (!this._secondaryShown) return
        this._secondaryShown = false
        if (definition.onHide) definition.onHide.call(this)
      },
      onInlinePullRefresh() {
        if (!definition.onPullDownRefresh || this.data.pullRefreshing) return
        this.setData({ pullRefreshing: true })
        return Promise.resolve(definition.onPullDownRefresh.call(this)).finally(() => this.setData({ pullRefreshing: false }))
      }
    }
  }
}
module.exports = { inlinePage }
