const assert = require('node:assert/strict')
let definition, finish
const home = { route: 'pages/stock/index', data: { selected: {} }, clearQuery() { this.data.selected = null } }
global.Component = value => { definition = value }
global.getCurrentPages = () => [home]
global.wx = { switchTab(options) { finish = options.success }, showToast() {} }
require('./index')
async function run() {
  const tab = { ...definition.methods, data: { ...definition.data, selected: 0 }, setData(values) { Object.assign(this.data, values) } }
  assert.deepEqual(tab.data.list.map(item => item.text), ['首页', '规则说明', '我的'])
  const tap = index => tab.switchTab({ currentTarget: { dataset: { index } } })
  await tap(0); assert(home.data.selected, 'same root tap does not mutate page data')
  const opening = tap(1)
  assert.equal(tab.data.navigating, true)
  assert.equal(await tap(2), false, 'repeat tap cannot push another page while navigation is pending')
  finish(); await opening
  assert.equal(tab.data.navigating, false)
  assert.equal(await tap(10), false)
  console.log('bottom menu tests passed: new entries, Home reset, duplicate-tap prevention and pending cleanup')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
