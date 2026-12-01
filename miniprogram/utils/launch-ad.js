const { supported } = require('./rewarded-access')

function validConfig(value, version) {
  return value && Object.keys(value).length === 4 && typeof value.enabled === 'boolean'
    && value.type === 'interstitial' && typeof value.unitId === 'string'
    && (!value.unitId || /^adunit-[A-Za-z0-9]{1,64}$/.test(value.unitId))
    && (!value.enabled || Boolean(value.unitId))
    && Array.isArray(value.allowedVersions) && value.allowedVersions.length > 0 && value.allowedVersions.length <= 20
    && value.allowedVersions.every(v => typeof v === 'string' && /^\d+\.\d+\.\d+$/.test(v))
    && value.allowedVersions.includes(version)
}

// One attempt for this App lifetime. Does not gate navigation, retry, award or
// control the native close button. Startup frequency restrictions remain native.
function createLaunchAd({ fetchConfig, version, platform = () => wx } = {}) {
  let attempted = false, disposed = false, generation = 0, ad = null
  let settled = false, showing = false, lastResult = 'idle', resolveClose = null
  const cleanup = () => {
    const current = ad
    ad = null
    if (!current) return
    for (const f of [() => current.offClose && current.offClose(onClose),
      () => current.offError && current.offError(onError), () => current.destroy && current.destroy()]) {
      try { f() } catch (_) { /* Disposal cannot block the app. */ }
    }
  }
  const finish = reason => {
    if (settled) return
    settled = true; showing = false; lastResult = reason
    cleanup()
    if (resolveClose) resolveClose(reason)
    resolveClose = null
  }
  const onClose = () => finish('closed')
  const onError = () => finish('unavailable')
  return {
    async tryShow(isCurrent = () => true) {
      if (attempted || disposed) return 'already-attempted'
      attempted = true
      const epoch = generation
      const current = () => !disposed && generation === epoch && isCurrent()
      try {
        const config = await fetchConfig()
        if (!current()) return (lastResult = 'cancelled')
        if (!validConfig(config, version) || !config.enabled) return (lastResult = 'disabled')
        const api = platform()
        if (!api.createInterstitialAd || !supported(api, [2, 6, 0])) return (lastResult = 'unsupported')
        ad = api.createInterstitialAd({ adUnitId: config.unitId })
        ad.onClose(onClose)
        ad.onError(onError)
        const closed = new Promise(resolve => { resolveClose = resolve })
        if (!current()) { finish('cancelled'); return closed }
        showing = true; lastResult = 'showing'
        // No load/retry loop:2001 (startup restriction), no fill or any failure
        // all skip this launch without displaying later over another screen.
        Promise.resolve(ad.show()).catch(onError)
        return closed
      } catch (_) {
        if (ad) finish('unavailable')
        return (lastResult = 'unavailable')
      }
    },
    background() {
      // A pending fetch may not pop up after app resume. Native ad hide does
      // not dispose a showing instance; only its own close/error does.
      if (!showing) generation++
    },
    dispose() { disposed = true; generation++; finish('cancelled') },
    state: () => ({ attempted, showing, lastResult })
  }
}
module.exports = { createLaunchAd, validConfig }
