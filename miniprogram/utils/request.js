// 统一请求层：生产使用微信云托管，本地开发可切换到 wx.request。

function sendRequest(options, binary = false) {
  const { url, method = 'GET', data = {}, timeout = 8000, retry = 1 } = options
  const app = getApp()
  const globalData = (app && app.globalData) || {}
  let baseUrl = globalData.apiBaseUrl || ''
  if (globalData.localDevelopmentOnly) {
    baseUrl = globalData.devApiBaseUrl || 'http://127.0.0.1:8787'
    if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(baseUrl)) return Promise.reject(new Error('本地候选禁止访问云端服务'))
  }
  if (!baseUrl && globalData.devApiBaseUrl && wx.getAccountInfoSync) {
    try {
      const envVersion = wx.getAccountInfoSync().miniProgram.envVersion
      if (envVersion === 'develop') baseUrl = globalData.devApiBaseUrl
    } catch (error) {
      // 部分旧基础库没有 getAccountInfoSync，继续使用云托管调用。
    }
  }
  return new Promise((resolve, reject) => {
    const startedAt = Date.now()
    let attempts = 0
    const recordTiming = statusCode => {
      // Volatile diagnostic ring: no query, token, security, inputs or user IDs.
      const rows = globalData.requestPerformance || (globalData.requestPerformance = [])
      rows.push({ path: url.split('?')[0].replace(/\/jobs\/[^/]+$/, '/jobs/{id}'), method,
        transport: baseUrl ? 'https' : 'callContainer', durationMs: Date.now() - startedAt,
        statusCode: statusCode || 0, attempts })
      if (rows.length > 30) rows.splice(0, rows.length - 30)
    }
    const send = () => {
      attempts += 1
      const query = method === 'GET' && data && Object.keys(data).length
        ? `?${Object.keys(data).filter((key) => data[key] !== undefined && data[key] !== null).map((key) => `${encodeURIComponent(key)}=${encodeURIComponent(data[key])}`).join('&')}`
        : ''
      const requestPath = `${url}${query}`
      const handleSuccess = (response) => {
        recordTiming(response.statusCode)
        if (binary && response.statusCode === 200 && response.data instanceof ArrayBuffer) {
          resolve(response.data)
          return
        }
        if (response.statusCode >= 200 && response.statusCode < 300 && response.data && response.data.code === 0) {
          resolve(response.data)
          return
        }
        const error = new Error((response.data && (response.data.message || response.data.errorMsg)) || `HTTP ${response.statusCode}`)
        error.statusCode = response.statusCode
        error.code = response.data && response.data.code
        error.data = response.data && response.data.data
        reject(error)
      }
      const handleFail = (error) => {
        if (attempts <= retry) {
          send()
          return
        }
        recordTiming(0)
        reject(error)
      }

      if (baseUrl) {
        wx.request({
          url: `${baseUrl}${requestPath}`,
          method,
          data,
          timeout,
          ...(binary ? { dataType: 'other', responseType: 'arraybuffer' } : {}),
          success: handleSuccess,
          fail: handleFail
        })
        return
      }

      if (!wx.cloud || !wx.cloud.callContainer) {
        reject(new Error('当前基础库不支持微信云托管'))
        return
      }
      wx.cloud.callContainer({
        config: { env: globalData.cloudEnv },
        path: requestPath,
        header: {
          'X-WX-SERVICE': globalData.cloudService,
          'content-type': 'application/json'
        },
        method,
        data: method === 'GET' ? {} : data,
        timeout,
        ...(binary ? { dataType: 'other', responseType: 'arraybuffer' } : {}),
        success: handleSuccess,
        fail: handleFail
      })
    }
    send()
  })
}

function request(options) { return sendRequest(options) }
function requestBinary(options) { return sendRequest(options, true) }
module.exports = { request, requestBinary }
