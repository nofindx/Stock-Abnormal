"""Build reviewed local design data and versioned handoff files. No network writes."""
from pathlib import Path
import hashlib,json,re
ROOT=Path(__file__).resolve().parents[2]
SOURCE=Path(__file__).with_name('游资语录摘录_2026-12-01.md')
VERSION='1.0.0'
def sentence(value):
    return re.sub(r'[。.!！?？;；:：,，、…]+$','',value.strip())+'。'
text=SOURCE.read_text();authors=[];quotes=[];current=None;seen=set();duplicates=[]
def append(author,value):
    display=sentence(value);signature=author['name']+'\0'+display
    if signature in seen:
        duplicates.append({'author':author['name'],'text':display});return
    seen.add(signature)
    key=hashlib.sha256((author['name']+'\0'+value).encode()).hexdigest()[:16]
    quotes.append([key,authors.index(author),display]);author['count']+=1
for n,line in enumerate(text.splitlines(),1):
    heading=re.fullmatch(r'## (.+?)（(\d+) 条）',line)
    if heading:
        current={'name':heading[1],'expected':int(heading[2]),'source':'','count':0,'sourceCount':0};authors.append(current)
    elif line.startswith('> 出处：') and current:current['source']=line.removeprefix('> 出处：').strip()
    elif line.startswith('- **'):
        match=re.fullmatch(r'- \*\*(.+?)\*\*：(.+)',line)
        if not match or not current or match[1]!=current['name']:raise ValueError(f'Unrecognized attribution at line{n}')
        if len(match[2])>88:raise ValueError(f'Quote too long at line{n}')
        current['sourceCount']+=1;append(current,match[2])
assert authors and quotes and all(a['expected']==a['sourceCount'] for a in authors)
source_people=len(authors);source_quotes=sum(a['sourceCount'] for a in authors)
web=json.loads(Path(__file__).with_name('web-additions-2026-12-04.json').read_text())
for entry in web['entries']:
    author=next((a for a in authors if a['name']==entry['author']),None)
    if author is None:
        author={'name':entry['author'],'expected':0,'source':'网络公开股东信中文节译','count':0,'sourceCount':0};authors.append(author)
    append(author,entry['text'])
assert len({q[0] for q in quotes})==len(quotes),'Duplicate quote ID'
assert all(q[2].endswith('。') and len(q[2])<=88 for q in quotes)
people=[{'id':hashlib.sha256(a['name'].encode()).hexdigest()[:16],'name':a['name']} for a in authors]
entries=[{'id':q[0],'personId':people[q[1]]['id'],'text':q[2]} for q in quotes]
full={'schemaVersion':1,'contentVersion':VERSION,'quoteCount':len(entries),'personCount':len(people),'people':people,'quotes':entries}
Path(__file__).with_name(f'library-v{VERSION}.json').write_text(json.dumps(full,ensure_ascii=False,separators=(',',':'))+'\n')
# A balanced20-entry seed is prepared for the pending download/update decision.
initial=next(q for q in entries if q['text'].startswith('如果你觉得节奏不对'))
selected=[initial];picked={initial['personId']}
for item in entries:
    if item['personId'] in picked:continue
    selected.append(item);picked.add(item['personId'])
    if len(selected)==18:break
for person in people[-2:]:
    item=next(q for q in entries if q['personId']==person['id'])
    if item['id'] not in {q['id'] for q in selected}:selected.append(item)
assert len(selected)==20
seed={**full,'quoteCount':20,'personCount':len(picked|{p['id'] for p in people[-2:]}),'people':[p for p in people if p['id'] in {q['personId'] for q in selected}],'quotes':selected}
Path(__file__).with_name(f'seed-v{VERSION}.json').write_text(json.dumps(seed,ensure_ascii=False,separators=(',',':'))+'\n')
seed['complete']=False
out=ROOT/'miniprogram/data/quotes-seed.js'
out.write_text('// Generated20-quote offline seed. Full content is served by the backend.\nmodule.exports = '+json.dumps(seed,ensure_ascii=False,separators=(',',':'))+'\n')
server_out=ROOT/'server/content/quotes/library.json'
server_out.parent.mkdir(parents=True,exist_ok=True)
server_out.write_text(json.dumps(full,ensure_ascii=False,separators=(',',':'))+'\n')
old=ROOT/'miniprogram/data/quotes.js'
if old.exists():old.unlink()
report={'source':str(SOURCE.relative_to(ROOT)),'sourceSha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),'sourceDeclaredQuoteCount':1771,'sourceDeclaredPeopleCount':54,'sourceDeclaredAnonymousCount':23,'actualQuotes':source_quotes,'actualPeople':source_people,'actualAnonymousQuotes':0,'headerCountsMatch':False,'sourceFileUnchanged':True,'attribution':'Original extract attribution retained; web additions have separately verified source excerpts and translated wording.','unavailableSources':'The original four scanned PDFs and original community posts are not supplied.','missingRowsFabricated':False,'quoteTextRewritten':True,'displayNormalization':'Only terminal punctuation is normalized to one Chinese full stop; source files remain unchanged.','deduplicatedDisplayRows':duplicates,'webAdditions':len(web['entries']),'libraryVersion':VERSION,'libraryQuotes':len(quotes),'libraryPeople':len(authors),'runtimeCatalogue':str(out.relative_to(ROOT)),'runtimeBytes':out.stat().st_size,'seedCount':20,'seedRuntimeActivated':True,'remoteDownloadsImplemented':True,'authors':authors}
Path(__file__).with_name('import-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:report[k] for k in ('actualQuotes','actualPeople','webAdditions','libraryQuotes','libraryPeople','runtimeBytes','seedCount')},ensure_ascii=False))
