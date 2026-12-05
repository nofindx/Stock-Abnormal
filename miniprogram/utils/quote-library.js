const { sha256, utf8 } = require('./sha256')
const { request } = require('./request')
const CACHE_KEY = 'stockQuoteLibrary.v1'
const DAY = 24 * 60 * 60 * 1000, BACKOFF = 60 * 60 * 1000, LIMIT = 512 * 1024
const VERSION = /^\d{1,6}\.\d{1,6}\.\d{1,6}$/
const ID = /^[a-f0-9]{16}$/
function compareVersion(a, b) {
  const left = a.split('.').map(Number), right = b.split('.').map(Number)
  for (let i = 0; i < 3; i++) if (left[i] !== right[i]) return left[i] > right[i] ? 1 : -1
  return 0
}
function validateLibrary(raw) {
  if (!raw || raw.schemaVersion !== 1 || !VERSION.test(raw.contentVersion)
      || !Array.isArray(raw.people) || !Array.isArray(raw.quotes)
      || raw.people.length !== raw.personCount || raw.quotes.length !== raw.quoteCount
      || !raw.personCount || raw.personCount > 1000 || !raw.quoteCount || raw.quoteCount > 10000) throw Error('语录库结构无效')
  const people = new Map(), ids = new Set()
  for (const person of raw.people) {
    if (!person || !ID.test(person.id) || typeof person.name !== 'string' || !person.name.trim()
        || person.name.length > 40 || people.has(person.id)) throw Error('语录人物无效')
    people.set(person.id, { id: person.id, name: person.name, count: 0, quotes: [] })
  }
  for (const row of raw.quotes) {
    if (!row || !ID.test(row.id) || ids.has(row.id) || !people.has(row.personId)
        || typeof row.text !== 'string' || !row.text.trim() || row.text.length > 88 || !row.text.endsWith('。')) throw Error('语录内容无效')
    ids.add(row.id)
    const person = people.get(row.personId)
    person.quotes.push({ id: row.id, text: row.text, author: person.name }); person.count++
  }
  if ([...people.values()].some(person => !person.count)) throw Error('语录人物无内容')
  return { authors: [...people.values()], total: raw.quoteCount, version: raw.contentVersion }
}
function validateManifest(raw) {
  if (!raw || raw.schemaVersion !== 1 || !VERSION.test(raw.contentVersion) || !/^[a-f0-9]{64}$/.test(raw.sha256)
      || !Number.isInteger(raw.byteLength) || raw.byteLength < 1 || raw.byteLength > LIMIT
      || !Number.isInteger(raw.quoteCount) || raw.quoteCount < 1 || raw.quoteCount > 10000
      || !Number.isInteger(raw.personCount) || raw.personCount < 1 || raw.personCount > 1000) throw Error('语录版本信息无效')
  return raw
}
function readContent(content, digest, byteLength) {
  if (typeof content !== 'string' || content.length > LIMIT) throw Error('语录内容不完整')
  const bytes = utf8(content).length
  if (bytes > LIMIT || byteLength != null && bytes !== byteLength || sha256(content) !== digest) throw Error('语录内容校验失败')
  return validateLibrary(JSON.parse(content))
}
function createQuoteClient({ seed, fetcher, storage, now = Date.now }) {
  let library, content = '', digest = '', checkedAt = null, retryAt = 0, inflight = null
  function catalogue() {
    if (library) return library
    library = validateLibrary(seed())
    try {
      const saved = storage.get(CACHE_KEY)
      if (saved && typeof saved.sha256 === 'string') {
        const cached = readContent(saved.content, saved.sha256)
        if (compareVersion(cached.version, library.version) >= 0) {
          library = cached; content = saved.content; digest = saved.sha256
          if (Number.isFinite(saved.checkedAt) && saved.checkedAt >= 0 && saved.checkedAt <= now()) checkedAt = saved.checkedAt
        }
      }
    } catch (_) { /* Only this optional cache is ignored; watchlist storage is untouched. */ }
    return library
  }
  const shouldSync = () => {
    catalogue(); const time = now()
    return time >= retryAt && (checkedAt == null || time < checkedAt || time - checkedAt >= DAY)
  }
  function sync({ force = false } = {}) {
    catalogue()
    if (inflight) return inflight
    if (!force && !shouldSync()) return Promise.resolve({ status: 'skipped', library })
    inflight = Promise.resolve().then(async () => {
      const manifest = validateManifest(await fetcher('/api/quotes/manifest'))
      const comparison = compareVersion(manifest.contentVersion, library.version)
      if (comparison < 0 || content && comparison === 0 && manifest.sha256 !== digest) throw Error('语录版本已变化，请稍后重试')
      let next = library, nextContent = content, nextDigest = digest, status = 'current'
      if (!content || manifest.sha256 !== digest) {
        const response = await fetcher('/api/quotes/library', { version: manifest.contentVersion })
        if (!response || response.contentVersion !== manifest.contentVersion || response.sha256 !== manifest.sha256) throw Error('语录版本不一致')
        next = readContent(response.content, manifest.sha256, manifest.byteLength)
        if (next.version !== manifest.contentVersion || next.total !== manifest.quoteCount || next.authors.length !== manifest.personCount) throw Error('语录数量不一致')
        nextContent = response.content; nextDigest = manifest.sha256; status = 'updated'
      } else if (next.total !== manifest.quoteCount || next.authors.length !== manifest.personCount) throw Error('语录数量不一致')
      const completedAt = now()
      // Commit one complete versioned object before changing the in-memory pointer.
      storage.set(CACHE_KEY, { content: nextContent, sha256: nextDigest, checkedAt: completedAt })
      library = next; content = nextContent; digest = nextDigest; checkedAt = completedAt; retryAt = 0
      return { status, library }
    }).catch(error => {
      retryAt = now() + BACKOFF
      throw error
    }).finally(() => { inflight = null })
    return inflight
  }
  return { catalogue, sync, shouldSync }
}
const client = createQuoteClient({ seed: () => require('../data/quotes-seed'),
  fetcher: (url, data) => request({ url, data, timeout: 8000, retry: 0 }).then(response => response.data),
  storage: { get: key => wx.getStorageSync(key), set: (key, value) => wx.setStorageSync(key, value) } })
const catalogue = () => client.catalogue()
function chooseQuote(authorId = '', previousId = '', random = Math.random) {
  const { authors } = catalogue(), selected = authors.find(author => author.id === authorId)
  const pool = selected ? [selected] : authors
  const at = Math.min(pool.length - 1, Math.max(0, Math.floor(random() * pool.length)))
  const candidates = pool[at].quotes.filter(quote => quote.id !== previousId)
  const available = candidates.length ? candidates : pool[at].quotes
  // If this author has only one line, avoid repeating it by choosing a different person.
  if (!selected && available.length === 1 && available[0].id === previousId && pool.length > 1) return pool[(at + 1) % pool.length].quotes[0]
  return available[Math.min(available.length - 1, Math.max(0, Math.floor(random() * available.length)))]
}
function initialQuote() {
  const first = catalogue().authors.find(person => person.name === '炒股养家') || catalogue().authors[0]
  return first.quotes.find(quote => quote.text.startsWith('如果你觉得节奏不对')) || first.quotes[0]
}
function quoteById(id) {
  if (!ID.test(String(id || ''))) return null
  for (const author of catalogue().authors) { const quote = author.quotes.find(item => item.id === id); if (quote) return quote }
  return null
}
function createQuoteBatch({ first = null, excludeIds = [], size = 10, random = Math.random } = {}) {
  const limit = Math.min(10, Math.max(1, Math.floor(size) || 10)), rows = first ? [first] : []
  const excluded = new Set(excludeIds), used = new Set(rows.map(row => row.id))
  // Prefer quotes outside the previous batch, then fall back only if the local
  // catalogue is too small. Each draw weights eligible people equally.
  for (const fallback of [false, true]) {
    const people = catalogue().authors.map(person => ({ quotes: person.quotes.filter(quote =>
      !used.has(quote.id) && excluded.has(quote.id) === fallback) })).filter(person => person.quotes.length)
    while (rows.length < limit && people.length) {
      const at = Math.min(people.length - 1, Math.max(0, Math.floor(random() * people.length)))
      const person = people[at], index = Math.min(person.quotes.length - 1, Math.max(0, Math.floor(random() * person.quotes.length)))
      const quote = person.quotes.splice(index, 1)[0]
      rows.push(quote); used.add(quote.id)
      if (!person.quotes.length) people.splice(at, 1)
    }
  }
  return rows
}
module.exports = { catalogue, chooseQuote, initialQuote, quoteById, createQuoteBatch, syncLibrary: options => client.sync(options), shouldSyncLibrary: () => client.shouldSync(), createQuoteClient, validateLibrary, CACHE_KEY }
