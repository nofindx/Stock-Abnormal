// Proxy documents use the same cloud transport as business APIs, not a separate
// download-domain allowlist. Opening is not closing: the native reader keeps
// reading the file after its success callback, so retain successful documents.
const { requestBinary } = require('./request')
let sequence = 0
const SESSION_FILES = new Set()
const MAX_FILE_AGE_MS = 24 * 60 * 60 * 1000
function cleanupPdfFiles() {
  // Only our own expired files, never this session's open documents. Best
  // effort on cold launch and before another download; no permanent registry.
  try {
    const fs = wx.getFileSystemManager(), directory = wx.env.USER_DATA_PATH
    fs.readdir({ dirPath: directory, success({ files = [] }) {
      for (const name of files) {
        const match = /^announcement-(\d+)-\d+\.pdf$/.exec(name)
        const path = `${directory}/${name}`
        if (match && Date.now() - Number(match[1]) >= MAX_FILE_AGE_MS && !SESSION_FILES.has(path)) fs.unlink({ filePath: path, fail() {} })
      }
    }, fail() {} })
  } catch (_) { /* Expired-file cleanup must not block document reading. */ }
}
async function openPdf(url, options = {}) {
  const onError = typeof options.onError === 'function' ? options.onError : () => {}
  const assertCurrent = () => {
    if (typeof options.isCurrent === 'function' && !options.isCurrent()) {
      const error = new Error('公告阅读已取消'); error.code = 'DOCUMENT_OPEN_CANCELLED'; throw error
    }
  }
  let filePath = '', fs, opened = false
  try {
    assertCurrent()
    const path = String(url || '').match(/^(?:https:\/\/[^/?#]+)?(\/api\/monitor\/announcement\?[^#]+)$/)
    if (!path) throw new Error('公告地址无效')
    if (typeof wx.openDocument !== 'function' || typeof wx.getFileSystemManager !== 'function' || !wx.env || !wx.env.USER_DATA_PATH) throw new Error('当前基础库不支持 PDF 打开')
    cleanupPdfFiles()
    wx.showLoading({ title: '正在打开', mask: true })
    const buffer = await requestBinary({ url: path[1], timeout: 30000, retry: 0 })
    assertCurrent()
    const bytes = new Uint8Array(buffer)
    if (bytes.length < 5 || bytes.length > 20 * 1024 * 1024 || [37, 80, 68, 70, 45].some((value, i) => bytes[i] !== value)) throw new Error('公告 PDF 下载失败')
    fs = wx.getFileSystemManager()
    filePath = `${wx.env.USER_DATA_PATH}/announcement-${Date.now()}-${++sequence}.pdf`
    SESSION_FILES.add(filePath)
    await new Promise((resolve, reject) => fs.writeFile({ filePath, data: buffer, success: resolve, fail: reject }))
    assertCurrent()
    await new Promise((resolve, reject) => wx.openDocument({ filePath, fileType: 'pdf', showMenu: true, success: resolve, fail: reject }))
    opened = true
  } catch (error) {
    onError(error)
    throw error
  } finally {
    if (filePath && fs && !opened) {
      SESSION_FILES.delete(filePath)
      fs.unlink({ filePath, fail() {} })
    }
    wx.hideLoading()
  }
}
module.exports = { openPdf, cleanupPdfFiles }
