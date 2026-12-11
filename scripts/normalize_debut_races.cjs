// Apply exact class evidence before publication or canonical data checkpoint.
const fs=require('node:fs');
const path=require('node:path');
const zlib=require('node:zlib');
const assert=require('node:assert/strict');
const core=require('../assets/prediction-core.js');
const read=p=>JSON.parse(fs.readFileSync(p,'utf8'));
function save(p,value){
  const temp=p+'.debut.tmp';
  fs.writeFileSync(temp,JSON.stringify(value)+'\n');
  fs.renameSync(temp,p);
}
function names(dir,regex){return fs.existsSync(dir)?fs.readdirSync(dir).filter(n=>regex.test(n)).sort():[]}
function gradeRecords(root){
  const dir=path.join(root,'data/history_cache/race_grades');
  return Object.assign({},...names(dir,/^20\d\d\.json$/).map(n=>read(path.join(dir,n))));
}
function rawDay(root,date){
  const p=path.join(root,'data/history_cache/raw_racing/days',date.slice(0,4),date+'.json.gz');
  return fs.existsSync(p)?JSON.parse(zlib.gunzipSync(fs.readFileSync(p))):{};
}
function rawDebut(record,id,date){
  const rows=Object.values(record?.rows||{});
  if(!rows.length||!record?.sources?.length||rows.some(r=>String(r.race_id)!==String(id)||r.date!==date))return false;
  const labels=rows.map(r=>String(r.race_name||'').trim()).filter(Boolean);
  return labels.length>0&&labels.every(core.isDebutClass);
}
function evidence(r,date,grades,raw){
  if(core.hasDebutClass(r))return 'stored-class';
  const g=grades[String(r.raceId)];
  if(g?.date===date&&g?.grade==='新'&&g?.source)return 'verified-grade';
  if(rawDebut(raw[String(r.raceId)],r.raceId,date))return 'verified-result-name';
  return null;
}
function disable(r){
  const before=JSON.stringify(r);
  // Preserve official results, roster, odds and source facts.
  r.raceGrade='新';
  if(!r.raceName)r.raceName='新馬';
  r.prediction=null;r.danger=[];r.predictionDisabled=true;r.predictionDisabledReason='新馬戦';
  r.winMain=null;r.winStake=0;r.winReturn=0;r.stake=0;r.payout=0;
  r.status=r.result?'result-only':'pending';
  const m=r.modelMeta;
  if(m&&typeof m==='object'){
    delete m.singleWin;delete m.unifiedMain;delete m.labProduction;
    if(m.indexDetail)delete m.indexDetail.prediction;
  }
  return JSON.stringify(r)!==before;
}
function summary(days){
  core.clearRaceDetails();
  for(const d of days)for(const r of d.races)core.syncRaceDetailFromData(r,d.date);
  const totals={winStake:0,winReturn:0,triStake:0,triReturn:0};
  for(const d of days)for(const r of d.races){
    if(!core.predictionSettled(r))continue;
    const p=core.effectivePrediction(r);
    totals.winStake+=100;totals.winReturn+=core.winReturn(r,p);
    totals.triStake+=600*p.opponents.length;totals.triReturn+=core.trifectaReturn(r);
  }
  return {summary:core.overallSummary(days),totals};
}
function normalize(root,evidenceRoot=root,{apply=true}={}){
  const data=path.join(root,'data'),archive=path.join(data,'history_years'),indexPath=path.join(archive,'index.json');
  const grades=gradeRecords(evidenceRoot);
  const index=read(indexPath);
  const files=[path.join(data,'races.json'),...names(archive,/^20\d\d-\d\d\.json$/).map(n=>path.join(archive,n))];
  const stats={races:0,debut:0,leaked:0,changed:0,remaining:0,byYear:{},sources:{},examples:[]};
  const years=new Map(),changedYears=new Set();
  for(const file of files){
    const payload=read(file);let dirty=false;
    for(const day of payload.days){
      const y=day.date.slice(0,4);
      const per=stats.byYear[y]??={races:0,debut:0,leaked:0,changed:0};
      // Raw acquisition files are already verified against exact date/ID.
      const raw=rawDay(evidenceRoot,day.date);
      for(const r of day.races){
        stats.races++;per.races++;
        const source=evidence(r,day.date,grades,raw);
        if(!source)continue;
        stats.debut++;per.debut++;stats.sources[source]=(stats.sources[source]||0)+1;
        const leaked=!!r.prediction?.axes?.length;
        if(leaked){
          stats.leaked++;per.leaked++;
          if(stats.examples.length<20)stats.examples.push({date:day.date,raceId:r.raceId,source});
        }
        const result=JSON.stringify(r.result);
        if(disable(r)){
          stats.changed++;per.changed++;dirty=true;
          if(file!==files[0])changedYears.add(y);
        }
        assert.equal(JSON.stringify(r.result),result,'Official outcome changed');
        if(r.prediction!==null||r.winStake||r.stake||r.winReturn||r.payout||!r.predictionDisabled)stats.remaining++;
      }
    }
    if(file!==files[0]){
      const y=path.basename(file).slice(0,4);
      if(!years.has(y))years.set(y,[]);
      years.get(y).push(...payload.days);
    }
    if(dirty&&apply)save(file,payload);
  }
  for(const entry of index.years){
    const y=String(entry.year);
    if(!changedYears.has(y))continue;
    const days=years.get(y);
    assert.equal(days.length,entry.dateCount);
    assert.equal(days.reduce((n,d)=>n+d.races.length,0),entry.raceCount);
    Object.assign(entry,summary(days));
  }
  if(changedYears.size&&apply)save(indexPath,index);
  assert.equal(stats.remaining,0,'Confirmed debut prediction remains');
  return stats;
}
module.exports={evidence,disable,rawDebut,normalize};
if(require.main===module){
  const [root='.',source=root]=process.argv.slice(2);
  const stats=normalize(path.resolve(root),path.resolve(source));
  console.log('DEBUT NORMALIZATION',JSON.stringify(stats));
}
