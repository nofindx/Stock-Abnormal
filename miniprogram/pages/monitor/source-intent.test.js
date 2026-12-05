const assert = require('node:assert/strict')
const api = require('../../utils/api'), pdf = require('../../utils/open-pdf')
const { businessDateKey } = require('../../utils/business-boundary')
let reads = [], opened = [], toasts = []
global.wx = { showToast: value => toasts.push(value.title) }
api.getMonitor = () => new Promise((resolve, reject) => reads.push({ resolve, reject }))
pdf.openPdf = async (url, options) => { if (!options || options.isCurrent()) opened.push(url) }
const { createMonitorPage } = require('./controller')
const fact = { monitorKey: 'notice', ts_code: '002148.SZ', riskTone: 'severe-10d', pdfAvailable: true, sourceUrl: '/api/monitor/announcement?token=old' }
const latest = () => ({ items: [{ ...fact, sourceUrl: '/api/monitor/announcement?token=fresh' }] })
const tap = { currentTarget: { dataset: { url: fact.sourceUrl } } }
function page() {
  const p = createMonitorPage()
  p.data = { ...p.data, rawItems: [fact] }
  p.setData = values => Object.assign(p.data, values)
  p._monitorBusinessDate = businessDateKey(); p._monitorLoadedAt = Date.now() - 241000
  return p
}
async function run() {
  for (const action of ['hide', 'hide-show', 'unload']) {
    const p = page(), request = p.openSource(tap)
    assert.equal(p.openingSource, true)
    if (action === 'unload') p.onUnload()
    else { p.onHide(); if (action === 'hide-show') p._monitorHidden = false }
    reads.shift().resolve(latest()); await request
    assert.equal(opened.length, 0, action + ' invalidates the original intent permanently')
    assert.equal(p.openingSource, false)
  }
  const p = page(), leaving = p.openSource(tap)
  p.onHide(); reads.shift().reject(Error('offline')); await leaving
  assert.equal(toasts.length, 0, 'a hidden page cannot show a late failure')
  p._monitorHidden = false
  const newRead = p.openSource(tap), duplicated = p.openSource(tap)
  await duplicated
  assert.equal(reads.length, 1, 'duplicate click joins the guard')
  reads.shift().resolve(latest()); await newRead
  assert.equal(opened.length, 1, 'a new visible click is still allowed')
  const failing = page(), failed = failing.openSource(tap)
  reads.shift().reject(Error('offline')); await failed
  assert.equal(toasts.length, 1, 'visible failure remains explicit')
  const concurrent = page(), old = concurrent.openSource(tap)
  const oldRead = reads.shift(); concurrent.onHide(); concurrent._monitorHidden = false; concurrent.loadPromise = null
  const newer = concurrent.openSource(tap), newerRead = reads.shift()
  oldRead.resolve(latest()); await old
  assert.equal(concurrent.openingSource, true, 'old finally cannot release the new request guard')
  newerRead.resolve(latest()); await newer
  assert.equal(opened.length, 2)
  console.log('PDF intent tests passed: leave/return/unload, late error, duplicate, new intent and old-finally isolation')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
