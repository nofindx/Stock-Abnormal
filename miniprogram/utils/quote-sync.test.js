const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto')
const { createQuoteClient, CACHE_KEY } = require('./quote-library')
const { sha256 } = require('./sha256')
const seed = require('../data/quotes-seed')
const full = JSON.parse(fs.readFileSync(path.join(__dirname,'../../server/content/quotes/library.json'),'utf8'))
const packet = value => {
  const content = JSON.stringify(value), digest = sha256(content)
  const manifest = { schemaVersion:1,contentVersion:value.contentVersion,quoteCount:value.quoteCount,personCount:value.personCount,sha256:digest,byteLength:Buffer.byteLength(content) }
  return { manifest, body:{ ...manifest,content } }
}
async function run() {
  for (const text of ['', 'abc', '你好，世界。', '😀'.repeat(128), JSON.stringify(full)]) assert.equal(sha256(text),crypto.createHash('sha256').update(text).digest('hex'))
  let clock = 1000, requests = [], saved = new Map(), offline = false, broken = false, writeFailed = false, published = packet(full)
  const storage = { get:key=>saved.get(key),set(key,value){assert.equal(key,CACHE_KEY);if(writeFailed)throw Error('disk');saved.set(key,value)} }
  const make = () => createQuoteClient({ seed:()=>seed,storage,now:()=>clock,fetcher:async(url, data)=>{
    requests.push({url,data});if(offline)throw Error('offline')
    return url.endsWith('manifest') ? published.manifest : broken ? { ...published.body,content:published.body.content+'x' } : published.body
  } })
  const c = make(); assert.equal(c.catalogue().total,20)
  const first = c.sync(), same = c.sync({force:true}); assert.equal(first,same,'rapid sync clicks coalesce')
  assert.equal((await first).status,'updated');assert.equal(c.catalogue().total,1752)
  assert.equal(saved.size,1); assert.equal(requests.length,2)
  const timestamp = saved.get(CACHE_KEY).checkedAt
  assert.equal((await c.sync()).status,'skipped');assert.equal(requests.length,2)
  const cold = make(); assert.equal(cold.catalogue().total,1752); await cold.sync();assert.equal(requests.length,2,'cold cached24h return reads no network')
  clock += 24*3600000
  assert.equal((await c.sync()).status,'current'); assert.equal(requests.length,3,'same full version downloads manifest only')
  assert(saved.get(CACHE_KEY).checkedAt > timestamp)
  await c.sync({force:true});assert.equal(requests.length,4,'manual bypasses24h')
  const next = JSON.parse(JSON.stringify(full));next.contentVersion='1.0.1';next.quotes[0].text='新版确认的句子。';published=packet(next)
  broken = true;const previous = saved.get(CACHE_KEY)
  await assert.rejects(c.sync({force:true}));assert.equal(saved.get(CACHE_KEY),previous);assert.equal(c.catalogue().version,'1.0.0')
  const calls = requests.length;await c.sync();assert.equal(requests.length,calls,'automatic failures back off1h')
  broken = false;writeFailed=true;await assert.rejects(c.sync({force:true}));assert.equal(c.catalogue().version,'1.0.0','failed atomic storage commit cannot switch active pointer')
  writeFailed=false;assert.equal((await c.sync({force:true})).status,'updated');assert.equal(c.catalogue().version,'1.0.1')
  assert.equal(make().catalogue().version,'1.0.1','new cold instance loads verified cache')
  published=packet({...next,quotes:next.quotes.map((q,i)=>i? q:{...q,text:'同版本偷偷改变。'})})
  await assert.rejects(c.sync({force:true}),/版本已变化/)
  published=packet(full);await assert.rejects(c.sync({force:true}),/版本已变化/)
  for (const mutate of [
    value => {value.quotes[1].id=value.quotes[0].id},
    value => {value.quotes[0].personId='0000000000000000'},
    value => {value.quotes[0].text='没有句号'},
    value => {value.quoteCount--},
    value => {value.people[0].name=''},
    value => {value.schemaVersion=2}
  ]) {
    const invalid=JSON.parse(JSON.stringify(next));invalid.contentVersion='1.0.2';mutate(invalid);published=packet(invalid)
    await assert.rejects(c.sync({force:true}));assert.equal(c.catalogue().version,'1.0.1','invalid content cannot replace last known good library')
  }
  offline=true;await assert.rejects(c.sync({force:true}));assert.equal(c.catalogue().version,'1.0.1')
  saved.set(CACHE_KEY,{content:'bad',sha256:'bad'});assert.equal(make().catalogue().total,20,'corrupt cache falls back to seed')
  console.log('quote sync passed: SHA vectors,20 seed, full download,24h/cold reuse, same-version manifest only, manual override, single-flight, integrity and atomic failure, backoff, version rollback refusal')
}
run().catch(e=>{console.error(e);process.exitCode=1})
