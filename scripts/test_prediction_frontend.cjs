const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const root=path.resolve(__dirname,'..');
const core=require('../assets/prediction-core.js');
const src=fs.readFileSync(path.join(root,'app.js'),'utf8');
const model=fs.readFileSync(path.join(root,'assets/prediction-core.js'),'utf8');
const race={raceId:'fixture',venue:'東京',raceNo:1,horseCount:12,raceGrade:'GII',status:'hit',prediction:{axes:[1,2],opponents:[3,4]},result:{places:[[1],[2],[3]],winPayouts:[{horses:[1],payout:200}],trifectas:[{horses:[1,2,3],payout:1200}]}};
const day={date:'2026-12-06',races:[race]};
assert.deepEqual(core.daySummary(day),{hits:1,predictedCount:1,finishedCount:1,winRecovery:200,triRecovery:100});
assert.equal(core.coveredTrifecta(race.prediction,[3,2,1]),true);
assert.equal(core.coveredTrifecta(race.prediction,[3,4,1]),false);
const ctx=vm.createContext({fixture:day,console});
vm.runInContext(model+'\n'+src.slice(0,src.indexOf("if (document.readyState === 'loading')")),ctx);
assert.match(vm.runInContext('renderDay(fixture,true)',ctx),/<th>クラス<\/th>/);
assert.equal(vm.runInContext("resultRoleClass(3,{danger:[3]},{axes:[1,2],excluded:[3]})",ctx),'');
assert.equal(vm.runInContext("resultRoleClass(1,{}, {axes:[1,2]})",ctx),'result-role-main');
assert.equal(vm.runInContext("resultRoleClass(2,{}, {axes:[1,2]})",ctx),'result-role-second');
assert.doesNotMatch(vm.runInContext('renderDay({date:fixture.date,summary:daySummary(fixture)},false)',ctx),/<table/);
assert.match(vm.runInContext('renderDay({date:fixture.date,summary:daySummary(fixture)},false)',ctx),/200\.0%/);
assert.doesNotMatch(src,/openIndexDetail|race-detail-trigger|syncDesktopRaceCardWidths/);
console.log('Prediction frontend: exact settlement, race class column and deferred table tests passed');

assert.equal(vm.runInContext("escapeHtml('<img src=x>')",ctx),'&lt;img src=x&gt;');
assert.doesNotMatch(vm.runInContext("raceNameCell({venue:'<script>alert(1)</script>',raceNo:1})",ctx),/<script>/);
console.log('PASS escaped external race labels');


// Cross-language comparison uses the actual Python settlement/dashboard functions,
// not a second handwritten expected formula. No third-party Python dependencies.
const {execFileSync}=require('node:child_process');
const parity=JSON.parse(execFileSync('python3',['-c',`
import sys,json
sys.path.insert(0,'scripts')
import settlement_rules as s
from build_lab_dashboard import total_score
p={"axes":[1,2],"opponents":[3,4]}
result={"places":[[1,2],[3]],"winPayouts":[{"horses":[1],"payout":200},{"horses":[2],"payout":150}],"trifectas":[{"horses":[1,2,3],"payout":1200},{"horses":[2,1,3],"payout":1800},{"horses":[1,3,4],"payout":9900}]}
r={"raceId":"parity","horseCount":8,"prediction":p,"result":result,**s.fields(p,result)}
pending={"raceId":"pending","horseCount":8,"prediction":p,**s.fields(p)}
debut={"raceId":"debut","raceName":"新馬","predictionDisabled":True,"status":"result-only"}
cases=[{"2022":{"winStake":100,"triStake":600,"winROI":200,"triROI":100},"2023":{"winStake":300,"triStake":1200,"winROI":50,"triROI":150}},{"2022":{"winStake":100,"triStake":600,"winROI":0,"triROI":0}},{"2022":{"winStake":0,"triStake":0,"winROI":None,"triROI":None}},{"2022":{"winStake":100,"triStake":600,"winROI":100,"triROI":100},"2023":{"winStake":0,"triStake":0,"winROI":None,"triROI":None}},{"2022":None},{}]
print(json.dumps({"races":[r,pending,debut],"summary":{"hits":1,"predictedCount":2,"finishedCount":1,"winRecovery":100*r["winReturn"]/r["winStake"],"triRecovery":100*r["payout"]/r["stake"]},"cases":[{"rows":x,"score":total_score({"yearly":x})} for x in cases]}))
`],{cwd:root,encoding:'utf8'}));
assert.deepEqual(core.daySummary({races:parity.races}),parity.summary);
const labSource=fs.readFileSync(path.join(root,'logic-lab.js'),'utf8');
const labCtx=vm.createContext({console,fixtures:parity.cases});
vm.runInContext(labSource.slice(0,labSource.indexOf("$('back-to-top').addEventListener")),labCtx);
const scores=vm.runInContext('fixtures.map(f=>periodScore(Object.keys(f.rows),f.rows))',labCtx);
parity.cases.forEach((f,i)=>{if(f.score===null)assert.equal(scores[i],null);else assert.ok(Math.abs(scores[i]-f.score)<1e-9);});
console.log('PASS Python/JavaScript settlement and stake-weighted research score parity');
for(const [values,expected] of [
 [[72.1,89.9],{min:50,max:110,ticks:[50,60,70,80,90,100,110]}],
 [[100,100],{min:50,max:110,ticks:[50,60,70,80,90,100,110]}],
 [[50,110],{min:50,max:110,ticks:[50,60,70,80,90,100,110]}],
 [[49.9,110],{min:40,max:110,ticks:[40,50,60,70,80,90,100,110]}],
 [[50,110.1],{min:50,max:120,ticks:[50,60,70,80,90,100,110,120]}],
 [[0,121.2],{min:0,max:130,ticks:Array.from({length:14},(_,i)=>i*10)}],
 [[-1,0,29.9],{min:-10,max:110,ticks:Array.from({length:13},(_,i)=>-10+i*10)}]
]){
 labCtx.values=values;
 assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(distributionScale(values))',labCtx)),expected);
}
console.log('PASS point chart retains the standard 50–110 scale and extends by ten for outliers');

// Three independent round-wide ranks and descending metric ordering.
assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(Object.entries(EVALUATIONS).map(([key,v])=>[key,v.column,v.rankColumn,v.best,v.next]))',labCtx)),[
 ['research',1,2,'researchBest','validation'],
 ['validation',3,4,'validationBest','overall'],
 ['overall',5,6,'overallBest','research']
]);
labCtx.rankFixture={comparison:{validationYears:[2025],candidates:[
 {theoryNumber:'R1-01',score:95,totalScore:75,yearly:{2025:{winStake:100,triStake:100,winROI:60,triROI:60}}},
 {theoryNumber:'R1-02',score:70,totalScore:80,yearly:{2025:{winStake:100,triStake:100,winROI:95,triROI:95}}},
 {theoryNumber:'R1-03',score:80,totalScore:90,yearly:{2025:{winStake:100,triStake:100,winROI:80,triROI:80}}},
 {theoryNumber:'R1-04',score:95,totalScore:75},
 {theoryNumber:'R1-05'}
]}};
assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(candidateEntries(rankFixture).map(e=>[e.values[0],e.values[2],e.values[4],e.values[6]]))',labCtx)),[
 ['R1-01',1,3,3],['R1-02',4,1,2],['R1-03',3,2,1],['R1-04',2,null,4],['R1-05',null,null,null]
]);
for(const [metric,expected] of [['research',['R1-01','R1-04','R1-03','R1-02','R1-05']],['validation',['R1-02','R1-03','R1-01','R1-04','R1-05']],['overall',['R1-03','R1-02','R1-01','R1-04','R1-05']]]){
 labCtx.metric=metric;
 assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(candidateEntries(rankFixture).sort((a,b)=>compareCandidateEntries(a,b,metric)).map(e=>e.values[0]))',labCtx)),expected);
}
console.log('PASS three full-round ranks, descending metric ordering, stable ties and missing values');

// Missing prediction metadata must never fall back to a hard-coded race sample.
const sampleId='202601010811';
core.clearRaceDetails();
const saved={raceId:sampleId,horseCount:16,prediction:{axes:[1,2],opponents:[3,4],excluded:[5]}};
core.syncRaceDetailFromData(saved,'2026-08-23');
assert.deepEqual(core.effectivePrediction(saved),saved.prediction);
core.clearRaceDetails();
assert.deepEqual(core.effectivePrediction({raceId:sampleId}),{axes:[],opponents:[],excluded:[]});
// Old real metadata remains a supported compatibility path.
const old={raceId:'legacy',horseCount:8,modelMeta:{indexDetail:{horseCount:8,horses:Array.from({length:8},(_,i)=>({no:i+1,total:90-i*4,recentIndex:85-i*3,expectedPopularity:i+1}))}}};
core.syncRaceDetailFromData(old,'2022-01-01');
assert.equal(core.effectivePrediction(old).axes.length,2);
assert.ok(core.effectivePrediction(old).opponents.length);
assert.doesNotMatch(model,/RACE_INDEX_DETAILS|finalizeIndexDetail|assignExpectedPopularities/);
console.log('PASS saved prediction precedence and real-metadata legacy fallback without static sample');


// Every external date/year/summary field inserted into HTML is escaped,
// including the compatibility path that reads the original JSON files.
const hostile='"><img src=x onerror=alert(1)>';
ctx.hostile=hostile;
for(const expression of [
  "renderDay({date:hostile,summary:{hits:hostile,predictedCount:hostile}},false)",
  "renderYearGroup(hostile,{hits:hostile,finishedCount:hostile},false)",
  "raceNameCell({venue:hostile,raceNo:hostile})",
  "horseBox(hostile,{horseCount:12})"
]){
  const html=vm.runInContext(expression,ctx);
  assert.doesNotMatch(html,/<img\b/i);
  assert.match(html,/&lt;img/);
}
console.log('PASS escaped dates, years, counts, race labels and horse labels');


// Compact payloads can derive frames from a reliable field size. Uncertain
// and legacy incomplete rows must preserve their saved frame data.
const compactFixture=JSON.parse(execFileSync('python3',['-c',`
import sys,json
sys.path.insert(0,'scripts')
from build_prediction_lists import compact_race
r={"raceId":"frame-fixture","horseCount":12,"prediction":{"axes":[1,12],"opponents":[4,7]},"horseFrames":{"1":1,"12":8}}
bad={**r,"horseCount":8}
print(json.dumps({"original":r,"compact":compact_race(r),"uncertain":compact_race(bad)}))
`],{cwd:root,encoding:'utf8'}));
assert.equal(Object.hasOwn(compactFixture.compact,'horseFrames'),false);
assert.deepEqual(compactFixture.uncertain.horseFrames,compactFixture.original.horseFrames);
ctx.compactFixture=compactFixture;
assert.equal(vm.runInContext("renderRaceTable({races:[compactFixture.original]})===renderRaceTable({races:[compactFixture.compact]})",ctx),true);
console.log('PASS redundant frame removal and uncertain-frame preservation');

assert.equal(vm.runInContext("actionsStatus=true; researchAlive({state:'paused',checkpointAt:new Date().toISOString()})",labCtx),false);
assert.equal(vm.runInContext("researchAlive({state:'research',maintenance:{paused:true}})",labCtx),false);
assert.equal(vm.runInContext("researchAlive({state:'research'})",labCtx),true);
assert.equal(vm.runInContext("actionsStatus=null; researchAlive({state:'paused',checkpointAt:new Date().toISOString()})",labCtx),false);
console.log('PASS maintenance hold overrides running regression and recent checkpoints');


// Race class may arrive later than the race name, including grade-only rows.
// Debut results are retained but do not count toward predictions or ROI.
const debutFields=[{raceGrade:'新'},{raceClass:'２歳新馬'},{classHint:'メイクデビュー'},
  {grade:'新'},{raceName:'メイクデビュー東京'},{modelMeta:{indexDetail:{raceConditions:{raceClass:'新馬'}}}}];
for(const [i,fields] of debutFields.entries()){
  const r={...race,raceId:'debut-'+i,...fields};
  assert.equal(core.isDebutRace(r),true);
  assert.deepEqual(core.effectivePrediction(r),{axes:[],opponents:[],excluded:[]});
  assert.deepEqual(core.daySummary({races:[r]}),{hits:0,predictedCount:0,finishedCount:0,winRecovery:0,triRecovery:0});
  ctx.debutFixture=r;
  assert.equal(vm.runInContext('raceGrade(debutFixture)',ctx),'新');
}
assert.equal(core.isDebutRace({...race,raceName:'新潟記念'}),false);
const {evidence,disable,rawDebut}=require('./normalize_debut_races.cjs');
const hidden={...race,raceId:'202606050105',raceName:'',raceGrade:undefined,modelMeta:{indexDetail:{title:'中山5R',prediction:race.prediction}}};
const verified={ [hidden.raceId]:{date:'2026-12-05',grade:'新',source:'fixture'} };
assert.equal(evidence(hidden,'2026-12-05',verified,{}),'verified-grade');
assert.equal(evidence(hidden,'2026-12-06',verified,{}),null);
const raw={rows:{1:{race_id:hidden.raceId,date:'2026-12-05',race_name:'2歳新馬'}},sources:['fixture']};
assert.ok(rawDebut(raw,hidden.raceId,'2026-12-05'));
assert.ok(!rawDebut(raw,hidden.raceId,'2026-12-06'));
assert.ok(!rawDebut({...raw,rows:{...raw.rows,2:{...raw.rows[1],race_name:'未勝利'}}},hidden.raceId,'2026-12-05'));
const officialResult=JSON.stringify(hidden.result);
assert.ok(disable(hidden));
assert.equal(hidden.prediction,null);assert.equal(hidden.status,'result-only');
assert.equal(hidden.winStake+hidden.stake+hidden.winReturn+hidden.payout,0);
assert.equal(JSON.stringify(hidden.result),officialResult);
assert.equal(disable(hidden),false);
console.log('PASS exact debut evidence, result preservation and zero settlement across all class fields');
