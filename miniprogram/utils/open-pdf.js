// Proxy documents use the same cloud transport as business APIs, not a separate
// download-domain allowlist. The file is removed after the native reader opens.
const { requestBinary } = require('./request')
let sequence = 0
async function openPdf(url, options = {}) {
  const onError = typeof options.onError === 'function' ? options.onError : () => {}
  let filePath = '', fs
  try {
    const path = String(url || '').match(/^(?:https:\/\/[^/?#]+)?(\/api\/monitor\/announcement\?[^#]+)$/)
    if (!path) throw new Error('公告地址无效')
    if (typeof wx.openDocument !== 'function' || typeof wx.getFileSystemManager !== 'function' || !wx.env || !wx.env.USER_DATA_PATH) throw new Error('当前基础库不支持 PDF 打开')
    wx.showLoading({ title: '正在打开', mask: true })
    const buffer = await requestBinary({ url: path[1], timeout: 30000, retry: 0 })
    const bytes = new Uint8Array(buffer)
    if (bytes.length < 5 || bytes.length > 20 * 1024 * 1024 || [37, 80, 68, 70, 45].some((value, i) => bytes[i] !== value)) throw new Error('公告 PDF 下载失败')
    fs = wx.getFileSystemManager()
    filePath = `${wx.env.USER_DATA_PATH}/announcement-${Date.now()}-${++sequence}.pdf`
    await new Promise((resolve, reject) => fs.writeFile({ filePath, data: buffer, success: resolve, fail: reject }))
    await new Promise((resolve, reject) => wx.openDocument({ filePath, fileType: 'pdf', showMenu: true, success: resolve, fail: reject }))
  } catch (error) {
    onError(error)
    throw error
  } finally {
    if (filePath && fs) fs.unlink({ filePath, fail() {} })
    wx.hideLoading()
  }
}
module.exports = { openPdf }
