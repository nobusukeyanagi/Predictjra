// Build a content-addressed, month-sharded public race catalogue using the exact
// same settlement functions as the browser. The original public and research
// snapshots are read-only; old compact files remain as a compatibility fallback.
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const core=require('../assets/prediction-core.js');
const uiContext=vm.createContext({console});
const appSource=fs.readFileSync(path.join(__dirname,'../app.js'),'utf8');
vm.runInContext(fs.readFileSync(path.join(__dirname,'../assets/prediction-core.js'),'utf8')+'\n'+appSource.slice(0,appSource.indexOf("if (document.readyState === 'loading')")),uiContext);
const displayRows=vm.runInContext(`days=>{
  clearRaceDetails();
  for(const day of days)for(const race of day.races)syncRaceDetailFromData(race,day.date);
  return days.map(day=>renderRaceTable(day).replace(/<td class="race-grade">[^<]*<\\/td>/g,'<td class="race-grade"></td>'));
}`,uiContext);
const root=path.resolve(process.argv[2]||'_site');
const data=path.join(root,'data'),lists=path.join(data,'race_lists');
const read=p=>JSON.parse(fs.readFileSync(p,'utf8'));
const encode=value=>JSON.stringify(value);
const hash=value=>crypto.createHash('sha256').update(value).digest('hex').slice(0,24);
const save=(p,value)=>fs.writeFileSync(p,encode(value));
const live=read(path.join(lists,'live.json'));
const liveYears=new Map();
for(const day of live.days.filter(d=>d.races?.length)){
  const year=day.date.slice(0,4);
  if(!liveYears.has(year))liveYears.set(year,[]);
  liveYears.get(year).push(day);
}
const archivePath=path.join(data,'history_years','index.json');
const archive=fs.existsSync(archivePath)?read(archivePath):{years:[]};
const years=new Map();
const shardDir=path.join(lists,'shards');
fs.mkdirSync(shardDir,{recursive:true});
let raceCount=0,monthBytes=0,originalCount=0;
const legacyAudit={saved:0,disabled:0,metadataFallback:0,missing:0};
function summarize(days){
  core.clearRaceDetails();
  for(const day of days)for(const race of day.races)core.syncRaceDetailFromData(race,day.date);
  return {summary:core.overallSummary(days),days:days.map(day=>({date:day.date,summary:core.daySummary(day)}))};
}
function verifyCompact(original,compact){
  const actual=original.filter(day=>day.races?.length);
  assert.deepEqual(actual.map(d=>[d.date,d.races.map(r=>r.raceId)]),compact.map(d=>[d.date,d.races.map(r=>r.raceId)]),'race/date coverage');
  assert.deepEqual(summarize(actual),summarize(compact),'published summary changed');
  assert.deepEqual(Array.from(displayRows(actual)),Array.from(displayRows(compact)),'published race table changed except grade enrichment');
  for(const day of actual)for(const race of day.races){
    const detail=race.modelMeta?.indexDetail;
    const disabled=core.isDebutRace(race);
    if(disabled)legacyAudit.disabled++;
    else if(race.prediction?.axes?.length===2)legacyAudit.saved++;
    else if(detail?.horses?.length)legacyAudit.metadataFallback++;
    else {legacyAudit.missing++;if(race.raceId==='202601010811')throw Error('Retired sample is required by actual race data');}
  }
  originalCount+=actual.reduce((n,d)=>n+d.races.length,0);
}
function addYear(year,days,summary){
  days=days.slice().sort((a,b)=>b.date.localeCompare(a.date));
  assert.equal(new Set(days.map(d=>d.date)).size,days.length,'duplicate date');
  const calculated=summarize(days);
  const meta=new Map(calculated.days.map(d=>[d.date,d]));
  const months=new Map();
  for(const day of days){
    const month=day.date.slice(0,7);
    assert.equal(month.slice(0,4),year);
    if(!months.has(month))months.set(month,[]);
    months.get(month).push(day);
    raceCount+=day.races.length;
  }
  for(const [month,group] of months){
    const payload=encode({days:group});
    const file='shards/'+month+'-'+hash(payload)+'.json';
    fs.writeFileSync(path.join(lists,file),payload);
    monthBytes+=Buffer.byteLength(payload);
    for(const day of group)meta.get(day.date).file=file;
  }
  if(summary) {
    for(const key of Object.keys(calculated.summary)){
      assert.ok(Math.abs(Number(summary[key])-Number(calculated.summary[key]))<1e-8,'archive summary mismatch '+year+' '+key);
    }
  }
  years.set(year,{year,summary:calculated.summary,days:[...meta.values()]});
}
verifyCompact(read(path.join(data,'races.json')).days,live.days.filter(d=>d.races?.length));
for(const [year,days] of liveYears)addYear(year,days);
for(const entry of archive.years||[]){
  const year=String(entry.year);
  if(liveYears.has(year)||!entry.summary)continue;
  const days=[];
  for(const file of entry.files||[]){
    assert.match(file,/^\d{4}-\d{2}\.json$/);
    assert.ok(file.startsWith(year+'-'));
    const compact=read(path.join(lists,file)).days.filter(d=>d.races?.length);
    verifyCompact(read(path.join(data,'history_years',file)).days,compact);
    days.push(...compact);
  }
  addYear(year,days,entry.summary);
}
assert.equal(raceCount,originalCount,'catalogue coverage');
console.log('LEGACY INDEX AUDIT',JSON.stringify(legacyAudit));
const recent=read(path.join(lists,'recent.json'));
const gradeRevision=require('node:child_process').execFileSync('python3',[path.join(__dirname,'race_grade_backfill.py'),'--revision'],{encoding:'utf8'}).trim();
assert.equal(recent.snapshot,live.snapshot,'recent snapshot mismatch');
const newest=[...liveYears.values()].flat().sort((a,b)=>b.date.localeCompare(a.date));
const expectedRecent=newest.filter(d=>d.date.slice(0,4)===newest[0]?.date.slice(0,4)).slice(0,2);
assert.deepEqual(recent.days,expectedRecent,'recent payload differs from live snapshot');
// Version 2 references recent dates rather than transferring their races twice.
const catalogue={version:2,gradeRevision,snapshot:live.snapshot,years:[...years.values()].sort((a,b)=>b.year.localeCompare(a.year)),recentDates:recent.days.map(day=>day.date)};
if(live.productionReplay)catalogue.productionReplay=live.productionReplay;
save(path.join(lists,'catalogue.json'),catalogue);
console.log('RACE CATALOGUE',JSON.stringify({races:raceCount,years:years.size,monthsBytes:monthBytes,recentBytes:fs.statSync(path.join(lists,'recent.json')).size,catalogueBytes:fs.statSync(path.join(lists,'catalogue.json')).size,liveBytes:fs.statSync(path.join(lists,'live.json')).size,verified:true}));
