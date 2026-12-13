const { client } = require('./ads-config')

function supported(platform, minimum) {
  let version = ''
  try {
    const info = platform.getAppBaseInfo ? platform.getAppBaseInfo() : platform.getSystemInfoSync()
    version = info.SDKVersion || ''
  } catch (_) { return false }
  const numbers = version.split('.').map(Number)
  if (numbers.length < 3 || numbers.some(n => !Number.isFinite(n))) return false
  for (let i = 0; i < 3; i++) {
    if (numbers[i] > minimum[i]) return true
    if (numbers[i] < minimum[i]) return false
  }
  return true
}

function createRewardedAccess({ config = client, platform = () => wx, consentTimeoutMs = 12000, adWatchdogMs = 45000 } = {}) {
  const grants = new Set()
  let epoch = 0, disposed = false, busy = null, cancelPending = null
  const grantKey = (feature, key) => JSON.stringify([feature, key])
  function request(feature, key, isCurrent = () => true) {
    if (disposed || !key) return Promise.resolve(false)
    if (grants.has(grantKey(feature, key))) return Promise.resolve(true)
    if (busy) return busy.feature === feature && busy.key === key ? busy.promise : Promise.resolve(false)
    const attemptEpoch = epoch
    const valid = () => !disposed && epoch === attemptEpoch && isCurrent()
    const grant = () => {
      if (!valid()) return false
      grants.add(grantKey(feature, key))
      return true
    }
    const task = (async () => {
      let policy = await config.policy(feature)
      if (!valid()) return false
      if (policy.mode === 'free') return true
      const api = platform()
      // Ad delivery is optional. An unavailable slot, unsupported SDK or
      // failed ad setup must never block the underlying calculation.
      if (!policy.ready || !policy.unitId || !api.createRewardedVideoAd || !supported(api, [2, 8, 0])) return grant()
      let consentUiFailed = false
      const consent = await new Promise(resolve => {
        let settled = false, consentTimer = null
        const settle = (confirmed, failOpen) => {
          if (settled) return
          settled = true
          if (consentTimer) clearTimeout(consentTimer)
          cancelPending = null
          consentUiFailed = failOpen
          resolve(confirmed)
        }
        cancelPending = () => settle(false, false)
        if (!api.showModal) return settle(false, true)
        consentTimer = setTimeout(() => settle(false, true), consentTimeoutMs)
        api.showModal({ title: '观看视频解锁',
          content: feature === 'simulation_10d' ? '完整观看视频，解锁本次页面的10日计算' : '完整观看视频，解锁本次页面的次日测算（可能暂无候选）',
          confirmText: '观看视频', cancelText: '暂不观看',
          success: result => settle(result.confirm === true, false), fail: () => settle(false, true) })
      })
      cancelPending = null
      if (!consent) return consentUiFailed ? grant() : false
      if (!valid()) return false
      // A confirmation may remain open beyond the configuration TTL.
      policy = await config.policy(feature)
      if (!valid()) return false
      if (policy.mode === 'free') return true
      if (!policy.ready || !policy.unitId) return grant()
      return new Promise(resolve => {
        let ad, settled = false, failOpenTimer = null, recovery = null, shown = false
        const finish = earned => {
          if (settled) return
          settled = true
          if (failOpenTimer) clearTimeout(failOpenTimer)
          if (ad) {
            for (const cleanup of [() => ad.offClose && ad.offClose(close),
              () => ad.offError && ad.offError(error), () => ad.destroy && ad.destroy()]) {
              try { cleanup() } catch (_) { /* Cleanup cannot turn a completion into another award. */ }
            }
          }
          cancelPending = null
          const accepted = earned && valid()
          if (accepted) grants.add(grantKey(feature, key))
          resolve(Boolean(accepted))
        }
        const close = result => finish(Boolean(result && result.isEnded === true))
        const unavailable = () => finish(true)
        const didShow = () => {
          if (settled) return
          shown = true
          // Bound loading, not the length of a successfully displayed video.
          if (failOpenTimer) clearTimeout(failOpenTimer)
        }
        const show = () => {
          if (settled) return
          if (!valid()) return finish(false)
          return ad.show()
        }
        const recover = () => {
          if (settled || recovery) return recovery
          // onError and a rejected show Promise can report the same failure.
          // Coalesce them into one load/show retry for this user action.
          recovery = Promise.resolve().then(() => {
            if (settled) return
            if (!valid()) return finish(false)
            if (!ad.load) throw new Error('Ad unavailable')
            return ad.load()
          }).then(show).then(didShow).catch(unavailable)
          return recovery
        }
        const error = () => shown ? unavailable() : recover()
        cancelPending = () => finish(false)
        try {
          // Inline secondary views share one native page. The default native
          // singleton can refer to the previously destroyed slot, even across
          // units. Each explicit attempt must own its own native instance.
          const options = { adUnitId: policy.unitId, multiton: true }
          if (supported(api, [3, 7, 7])) options.disableFallbackSharePage = true
          ad = api.createRewardedVideoAd(options)
          failOpenTimer = setTimeout(unavailable, adWatchdogMs)
          ad.onClose(close)
          ad.onError(error)
          Promise.resolve().then(show).then(() => { if (!recovery) didShow() }, recover)
        } catch (_) { unavailable() }
      })
    })().catch(() => grant())
    const pending = { feature, key, promise: null }
    pending.promise = task.finally(() => { if (busy === pending) busy = null })
    busy = pending
    return pending.promise
  }
  return {
    request,
    has: (feature, key) => grants.has(grantKey(feature, key)),
    reset() { epoch++; grants.clear() },
    dispose() { disposed = true; epoch++; grants.clear(); if (cancelPending) cancelPending() }
  }
}
module.exports = { createRewardedAccess, supported }
