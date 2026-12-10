'use strict';
const $=id=>document.getElementById(id);
const fmt=n=>n==null||!Number.isFinite(Number(n))?'―':Number(n).toLocaleString('ja-JP');
const pct=n=>n==null||!Number.isFinite(Number(n))?'―':Number(n).toFixed(2)+'%';
const scoreText=n=>Number.isFinite(n)?n.toFixed(2):'―';
const dt=x=>x?new Date(x).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo',hour12:false}):'―';
const node=(tag,t,cls)=>{const e=document.createElement(tag);if(t!=null)e.textContent=t;if(cls)e.className=cls;if(cls==='lab-summary-title')e.style.fontWeight='700';return e;};
const replace=(id,...items)=>$(id).replaceChildren(...items);
function row(body,cells){const tr=node('tr');for(const v of cells){tr.append(node('td',typeof v==='object'?v.t:v,typeof v==='object'?v.c:null));}body.append(tr);}
function empty(body,n,msg){const tr=node('tr');const td=node('td',msg);td.colSpan=n;tr.append(td);body.append(tr);}
const compare=(a,b)=>({t:pct(a),c:a==null||b==null?'':a>b?'lab-up':a<b?'lab-down':''});
// Overall ROI is total payout divided by total stake, not a mean of annual percentages.
function overallROI(years, records, type){
 let stake=0,payout=0;
 for(const y of years){
  const r=records?.[y],w=r?.[type+'Stake'],roi=r?.[type+'ROI'];
  if(!Number.isFinite(w)||w<0)return null;
  if(w===0)continue;
  if(!Number.isFinite(roi))return null;
  stake+=w;payout+=w*roi/100;
 }
 return stake>0?100*payout/stake:null;
}
function periodScore(years,records,baseline){
 const weighted=(rs,type,capped)=>{
  let stake=0,payout=0;
  for(const y of years){
   const r=rs?.[y],w=r?.[type+'Stake'],roi=r?.[type+(capped?'CappedROI':'ROI')];
   if(!Number.isFinite(w)||w<0||!Number.isFinite(roi))return null;
   stake+=w;payout+=w*roi/100;
  }
  return stake>0?100*payout/stake:null;
 };
 if(!years.length)return null;
 const diffs=[];
 for(const cap of [false,true])for(const type of ['win','tri']){
  const x=weighted(records,type,cap),z=weighted(baseline,type,cap);
  if(x==null||z==null)return null;
  diffs.push(x-z);
 }
 let worst=0;
 for(const y of years)for(const type of ['win','tri']){
  const x=records?.[y]?.[type+'ROI'],z=baseline?.[y]?.[type+'ROI'];
  if(!Number.isFinite(x)||!Number.isFinite(z))return null;
  worst=Math.min(worst,x-z);
 }
 return Math.min(...diffs.slice(0,2))+.15*Math.min(...diffs.slice(2))+.10*worst;
}
function gate(x){return x===true?'回収率条件通過':x===false?'回収率条件未通過':'未判定';}
function describe(c){
 if(!c)return '未選定';
 const s=c.spec||{};
 if(s.family==="expanded"){const names={raw:"生データ",recalculated:"再算出指数",hybrid:"生データ＋再算出指数",existing:"既存指数","index-blend":"既存指数＋再算出指数",full:"全情報融合"};return (names[s.config?.source||"raw"]||"拡張モデル")+" / 本番適用準備中";}
 const fam={index:'指数モデル',components:'個別成分モデル',market:'市場情報モデル',ensemble:'複合モデル',independent:'独立モデル'}[s.family]||s.family||'モデル';
 const main={policy:'D3',prob:'勝率',win:'勝率',edge:'期待値',value:'期待値',balanced:'バランス',direct:'直接収益推定',formula:'進化式'}[s.main]||s.main||'―';
 return [fam,s.danger?'危険馬除外':'危険馬除外なし','本命 '+main,s.second!=null?'対抗 '+s.second:null,s.other!=null?'相手 '+s.other:null,s.tri!=null?'三連単 '+s.tri:null,s.delta!=null?'選定頭数 '+(s.delta>0?'+':'')+s.delta:null,s.grammar?'進化理論 '+(s.pairMode==='joint'?'組合せ評価':'独立評価'):null,s.pool||null].filter(Boolean).join(' / ');
}
let data=null,showAll=false,showAllHistory=false,busy=false;
function kpi(label,value){const div=node('div',null,'lab-kpi');div.append(node('span',label),node('strong',value));return div;}
function renderCandidates(){const b=$('lab-candidates');b.replaceChildren();const list=data?.comparison?.candidates||[],years=Object.keys(data?.comparison?.baseline||{}).filter(y=>Number(y)<=2024);if(!list.length)empty(b,6,'理論の全年度検証を待っています');else list.slice(0,showAll?list.length:3).forEach((c,i)=>row(b,[i+1,c.theoryNumber||'―',{t:describe(c),c:'lab-left'},pct(overallROI(years,c.yearly,'win')),pct(overallROI(years,c.yearly,'tri')),scoreText(c.score)]));$('lab-more').hidden=list.length<=3;$('lab-more').textContent=showAll?'上位3件のみ表示':'すべて表示（'+list.length+'件）';}
function chart(history){
 const host=$('lab-chart');host.replaceChildren();
 if(!history.length){host.append(node('p','継続研究のラウンド1集計後に表示します。','lab-note'));return;}
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
 const width=Math.max(280,Math.round(host.clientWidth||640)),left=42,right=width-42;
 svg.setAttribute('viewBox',`0 0 ${width} 210`);svg.setAttribute('role','img');svg.setAttribute('aria-label','判定期間の単勝・三連単回収率と研究評価・総合評価の推移');
 const add=(tag,attrs,t)=>{let e=document.createElementNS(ns,tag);for(let [k,v] of Object.entries(attrs))e.setAttribute(k,v);if(t!=null)e.textContent=t;svg.append(e);return e;};
 const values=history.flatMap(h=>[h.champion?.check?.winROI,h.champion?.check?.triROI]).filter(Number.isFinite);
 const min=40,max=120;
 const scores=history.flatMap(h=>[h.champion?.score,h.champion?.totalScore]).filter(Number.isFinite);
 const scoreLow=Math.min(0,...scores),scoreHigh=Math.max(0,...scores);
 const scoreStep=Math.max(1,Math.ceil((scoreHigh-scoreLow)/4));
 let scoreMin=Math.floor(scoreLow/scoreStep)*scoreStep,scoreMax=scoreMin+4*scoreStep;
 if(scoreMax<scoreHigh)scoreMax+=scoreStep;
 const sy=v=>175-(v-scoreMin)/(scoreMax-scoreMin)*145;
 const x=i=>left+(history.length===1?(right-left)/2:i*(right-left)/(history.length-1)),y=v=>175-(v-min)/(max-min)*145;
 for(let i=0;i<=4;i++){const v=max-i*20;add('line',{x1:left,y1:y(v),x2:right,y2:y(v),stroke:'#dce3df'});add('text',{x:left-5,y:y(v)+4,'text-anchor':'end',fill:'#65716a','font-size':10},v.toFixed(0)+'%');}
 add('text',{x:left,y:15,fill:'#65716a','font-size':10},'回収率');
 add('text',{x:right,y:15,'text-anchor':'end',fill:'#315fba','font-size':10},'評価');
 for(let i=0;i<=4;i++){const v=scoreMax-i*(scoreMax-scoreMin)/4;add('text',{x:right+5,y:sy(v)+4,'text-anchor':'start',fill:'#315fba','font-size':10},Number(v.toFixed(2)).toString());}
 const defs=add('defs',{}),clip=document.createElementNS(ns,'clipPath'),rect=document.createElementNS(ns,'rect');
 clip.setAttribute('id','lab-roi-clip');rect.setAttribute('x',left-4);rect.setAttribute('y',30);rect.setAttribute('width',right-left+8);rect.setAttribute('height',145);clip.append(rect);defs.append(clip);
 const series=[['winROI','#174c35'],['triROI','#b3261e']];
 for(const [key,color] of series){const pts=history.map((h,i)=>[x(i),h.champion?.check?.[key]]).filter(p=>Number.isFinite(p[1]));if(pts.length>1)add('polyline',{points:pts.map(p=>p[0]+','+y(p[1])).join(' '),fill:'none',stroke:color,'stroke-width':2,'clip-path':'url(#lab-roi-clip)'});}
 const scoreColor='#315fba';
 const scorePoints=history.map((h,i)=>[x(i),h.champion?.score]).filter(p=>Number.isFinite(p[1]));
 if(scorePoints.length>1)add('polyline',{points:scorePoints.map(p=>p[0]+','+sy(p[1])).join(' '),fill:'none',stroke:scoreColor,'stroke-width':2,'clip-path':'url(#lab-roi-clip)'});
 
 const totalColor='#9357a5';
 const totalPoints=history.map((h,i)=>[x(i),h.champion?.totalScore]).filter(p=>Number.isFinite(p[1]));
 if(totalPoints.length>1)add('polyline',{points:totalPoints.map(p=>p[0]+','+sy(p[1])).join(' '),fill:'none',stroke:totalColor,'stroke-width':2,'clip-path':'url(#lab-roi-clip)'});
 
 const stride=Math.max(1,Math.ceil(history.length/Math.max(4,Math.floor((right-left)/55))));
 history.forEach((h,i)=>{if(i%stride===0||i===history.length-1)add('text',{x:x(i),y:192,'text-anchor':'middle',fill:'#65716a','font-size':10},h.round);});
 host.append(svg);const legend=node('div',null,'lab-chart-legend');legend.append(node('span','━ 単勝'),node('span','━ 三連単'),node('span','━ 研究評価'),node('span','━ 総合評価'));legend.children[0].style.color='#174c35';legend.children[1].style.color='#b3261e';legend.children[2].style.color=scoreColor;legend.children[3].style.color=totalColor;host.append(legend);
 if(values.some(v=>v<min||v>max))host.append(node('p','40～120%の範囲外の値はグラフ表示範囲外です。実数値は履歴表で確認できます。','lab-note'));
}
function adoptionTable(host,headers,rows,tableClass){
 const wrap=node('div',null,'lab-scroll'),table=node('table'),head=node('thead'),tr=node('tr'),body=node('tbody');
 if(tableClass)table.className=tableClass;
 headers.forEach(label=>tr.append(node('th',label)));head.append(tr);table.append(head,body);
 rows.forEach(cells=>row(body,cells));wrap.append(table);host.append(wrap);
}
function decision(v){return {t:v===true?'通過':v===false?'未通過':'未判定',c:v===true?'lab-up':v===false?'lab-down':''};}
function renderAdoption(d){
 const s=d.shadow,summary=$('lab-adoption-status'),hist=$('lab-adoption-historical');
 summary.replaceChildren();hist.replaceChildren();
 const events=d.production?.events||[];
 $('lab-production-section').hidden=!events.length;
 const active=events.filter(e=>e.effectiveDate<=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())).at(-1);
 const productionText=active&&active.id!=='unified-d3-main-v1'?(active.theoryNumber||active.id):'R0';
 const productionScore=productionText==='R0'?0:active?.totalScore;
 const status={promoted:'採用',adopted:'採用',not_qualified:'不採用',implementation_pending:'不採用（本番適用準備中）',pending:'判定保留',previously_adopted:'不採用（再採用対象外）'}[s?.status]||'判定待ち';
 summary.append(node('div','判定対象 '+(d.comparison?.champion?.theoryNumber||s?.theoryNumber||'―')+' ｜ 総合評価 '+scoreText(d.comparison?.champion?.totalScore)+' ｜ '+status,'lab-summary-title'),node('div','採用理論 '+productionText+' ｜ 総合評価 '+scoreText(productionScore)));
 if(s?.id&&d.comparison?.champion?.id&&s.id!==d.comparison.champion.id)summary.append(node('div','検証対象理論は最新の最良理論とは異なります。','lab-note'));
 hist.append(node('h2','判定結果'));
 const c=s?.historical?.checks||{},worst=s?.historical?.worstAnnualDelta;
 const results=s?.historicalResults||{};
 const pt=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'pt':'―';
 const roiKeys=capped=>capped?['winCappedROI','triCappedROI']:['winROI','triROI'];
 const roiText=(period,capped=false)=>{
  const a=results[period]?.candidate,[win,tri]=roiKeys(capped);
  if(!a)return '―';
  return '単勝 '+pct(a[win])+' ／ 三連単 '+pct(a[tri]);
 };
 const roiDecision=(period,capped=false)=>{
  const a=results[period]?.candidate,b=results[period]?.baseline,keys=roiKeys(capped);
  return decision(keys.every(k=>Number.isFinite(a?.[k])&&Number.isFinite(b?.[k]))?keys.every(k=>a[k]>=b[k]):undefined);
 };
 const gainText=period=>{
  const a=results[period]?.candidate,b=results[period]?.baseline;
  if(!a||!b)return '―';
  return '単勝 '+pt(a.winROI-b.winROI)+' ／ 三連単 '+pt(a.triROI-b.triROI);
 };
 adoptionTable(hist,['項目','条件','結果','判定'],[
 ['研究期間の回収率（通常）','単勝・三連単がR0以上',roiText('development'),roiDecision('development')],
 ['研究期間の回収率（高額配当制限）','単勝・三連単がR0以上',roiText('development',true),roiDecision('development',true)],
 ['研究期間の改善幅','単勝・三連単のいずれかが5pt以上改善',gainText('development'),decision(c.developmentGain)],
 ['判定期間の回収率（通常）','単勝・三連単がR0以上',roiText('check'),roiDecision('check')],
 ['判定期間の回収率（高額配当制限）','単勝・三連単がR0以上',roiText('check',true),roiDecision('check',true)],
 ['判定期間の改善幅','単勝・三連単のいずれかが5pt以上改善',gainText('check'),decision(c.checkGain)],
 ['年度別安定性','最大悪化10pt以内',pt(worst),decision(c.annualStability)]
 ],'lab-historical-table');
}

function renderRawRacing(d){
 const host=$('lab-raw-racing');host.replaceChildren();
 const coverage=d.rawRacing?.coverage,report=d.rawRacing?.research;
 if(!coverage){host.append(node('p','競走データ取得・照合中。','lab-note'));return;}
 const entries=Object.entries(coverage.years||{}).sort((a,b)=>Number(b[0])-Number(a[0]));
 host.append(node('p','最終取得 '+dt(coverage.updatedAt)));
 adoptionTable(host,['年度','対象レース','取得済み','全項目取得','出走馬欠損','不一致レース'],entries.map(([year,v])=>[year,fmt(v.expected),fmt(v.acquired),fmt(v.complete),fmt(v.runnerMissing),fmt(v.conflicts)]));
 host.append(node('p','取得元：'+Object.keys(coverage.sources||{}).join('・'),'lab-note'));
 if(d.round>=109){host.append(node('p','指数算出・生データ・融合モデルの研究結果は上部のラウンド結果・研究履歴に統合しました。','lab-note'));return;}
 if(!report){host.append(node('p','生データモデルの検証結果は集計待ちです。','lab-note'));return;}
 const part=node('div',null,'lab-adoption-part');host.append(part);
 part.append(node('h2','指数算出・生データ・融合研究（試験研究）'));
 const sourceNames={raw:'生データ',recalculated:'再算出指数',hybrid:'生データ＋再算出指数',existing:'既存指数', 'index-blend':'既存指数＋再算出指数',full:'全情報融合'};
 if(report.champion?.config)part.append(node('p','最良理論の情報源：'+(sourceNames[report.champion.config.source||'raw']||'―')+' ｜ 今回の探索：'+(sourceNames[report.lastSource]||'―')));
 if(report.round)part.append(node('p','ラウンド '+fmt(report.round)+' ｜ 検証済み理論数（累計） '+fmt(report.evaluatedTotal)+' ｜ 最良理論の評価値 '+scoreText(report.champion?.score)+'（R0：0.00）'));
 adoptionTable(part,['年度','検証レース','過去走情報あり','単勝 R0','単勝 最良','三連単 R0','三連単 最良'],Object.entries(report.years||{}).sort((a,b)=>Number(b[0])-Number(a[0])).map(([year,v])=>[year,fmt(v.races),pct(v.runners?100*v.rawHistoryRunners/v.runners:null),pct(v.baseline?.winROI),pct(v.raw_probability?.winROI),pct(v.baseline?.triROI),pct(v.raw_probability?.triROI)]));
 part.append(node('p','生データ・既存指数・再算出指数を組み合わせ、指数算出式から選馬方法まで探索します。2022～2024年の成績で理論を選定し、2025年以降は検証専用です。未取得項目・初期学習期間を含み、現在の採用判定には使用しません。'+(coverage.fingerprint!==report.fingerprint?' 最新取得分の再検証待ち。':''),'lab-note'));
}
function renderPeriods(d){
 const body=$('lab-periods');body.replaceChildren();
 const p=d.periods||{};
 const years=p.validationYears||[];
 row(body,['研究期間','2022～2024年（固定）','理論生成・進化・順位付け']);
 row(body,['判定期間','2025年以降（随時追加）','本番採用判定'+(years.length?' ／ 集計対象 '+years.join('・')+'年':'')]);
}
function renderHistory(){
 const hb=$('lab-history');hb.replaceChildren();const hist=[...(data?.history||[])].sort((a,b)=>b.round-a.round),more=$('lab-history-more');if(!hist.length)empty(hb,8,'継続研究の集計待ち');else hist.slice(0,showAllHistory?hist.length:3).forEach(h=>row(hb,[h.round,fmt(h.candidateCount),h.champion?.theoryNumber||'―',scoreText(h.champion?.score),scoreText(h.champion?.totalScore),pct(h.champion?.check?.winROI),pct(h.champion?.check?.triROI),['promoted','adopted'].includes(h.adoptionStatus)?'採用':['not_qualified','implementation_pending','previously_adopted'].includes(h.adoptionStatus)?'不採用':h.adoptionStatus==='pending'?'保留':'未判定']));
 more.hidden=hist.length<=3;more.textContent=showAllHistory?'最新3件のみ表示':'すべて表示（'+hist.length+'件）';more.setAttribute('aria-expanded',String(showAllHistory&&hist.length>3));
}
// Public Actions status is independent of the last published research checkpoint.
let actionsStatus=null,actionsCheckedAt=0,actionsCheckBusy=false;
const actionsURL='https://api.github.com/repos/nobusukeyanagi/Predictjra/actions/workflows/logic-lab.yml';
function researchAlive(d){
 if(actionsStatus!==null)return actionsStatus;
 const age=Date.now()-Date.parse(d?.checkpointAt||'');
 return Number.isFinite(age)&&age<10*60000;
}
function paintResearchState(d){
 const alive=researchAlive(d),tile=$('lab-kpis')?.firstElementChild;
 if(tile){
  tile.querySelector('strong').textContent=alive?'研究中':'停止中';
  tile.title=actionsStatus===null?'Actionsの状態を直接取得できないため、直近の保存時刻から推定しています。':'GitHub Actionsの稼働状況に基づく表示です。';
 }
 const r=d.rounds.find(x=>x.round===d.round),cell=$('lab-rounds')?.firstElementChild?.children[2];
 if(cell&&!r){
  cell.className=alive?'lab-step-active':'lab-step-pending';
  cell.setAttribute('aria-label','理論生成'+(alive?' 準備・実行中':' 未完了'));
 }
}
async function refreshActionsState(){
 if(actionsCheckBusy||Date.now()-actionsCheckedAt<180000)return;
 actionsCheckBusy=true;actionsCheckedAt=Date.now();
 try{
  const opts={cache:'no-store',headers:{Accept:'application/vnd.github+json'},signal:AbortSignal.timeout(8000)};
  const [workflow,runs]=await Promise.all([fetch(actionsURL,opts),fetch(actionsURL+'/runs?per_page=5',opts)]);
  if(!workflow.ok||!runs.ok)throw Error('Actions status unavailable');
  const w=await workflow.json(),r=await runs.json(),list=r.workflow_runs||[];
  const active=list.some(x=>['queued','in_progress','requested','waiting','pending'].includes(x.status));
  const last=list[0],age=Date.now()-Date.parse(last?.updated_at||'');
  // The continuation job deliberately waits 20 seconds (120 on retry);
  // allow a five-minute hand-off window before declaring a stop.
  actionsStatus=w.state==='active'&&(active||(last&&Number.isFinite(age)&&age<5*60000));
  actionsStatus=Boolean(actionsStatus);
 }catch(e){actionsStatus=null;}
 finally{actionsCheckBusy=false;if(data)paintResearchState(data);}
}
function render(d){
 data=d;$('lab-content').hidden=false;
 $('lab-load-status').hidden=true;
 $('lab-status').removeAttribute('title');
 $('lab-status').textContent='最終更新 '+dt(d.checkpointAt);
 const r=d.rounds.find(x=>x.round===d.round);
 const progressStatus=researchAlive(d)?'研究中':'停止中';
 replace('lab-kpis',kpi('状態',progressStatus),kpi('累計ラウンド',fmt(d.completedRounds)),kpi('累計研究理論数',fmt(d.candidateEvaluations)),kpi('累計検証年数',fmt(d.candidateYearEvaluations)));
 const rbody=$('lab-rounds');rbody.replaceChildren();{
  const years=[...new Set((d.years?.length?d.years:[2022,2023,2024,2025,2026]).map(Number))].sort((a,b)=>a-b);
  const completed=new Set((r?.years||[]).map(y=>Number(y.year)));
  const steps=[['理論生成',Boolean(r)],...years.map(y=>[String(y),completed.has(y)||Boolean(r?.complete)]),['採用判定',Boolean(r?.adoptionComplete)]];
  $('lab-progress-heading').colSpan=steps.length;
  row(rbody,['R'+d.round,fmt(r?.candidateCount),...steps.map(([label,done])=>({t:label,c:done?'lab-step-done':'lab-step-pending'}))]);
  steps.forEach(([label,done],i)=>{
   rbody.lastElementChild.children[i+2].setAttribute('aria-label',label+(done?' 完了':' 未完了'));
  });
 }
 paintResearchState(d);
 refreshActionsState();
 const c=d.comparison,b=$('lab-yearly'),v=$('lab-validation-yearly');b.replaceChildren();v.replaceChildren();
 const end=c?.validationEnd;
 $('lab-comparison-periods').textContent='研究期間：2022/01/01～2024/12/31';
 $('lab-validation-period').textContent='判定期間：2025/01/01～'+(end?end.replaceAll('-','/'):'集計対象末日未確認');
 $('lab-validation-best-label').textContent='前回最良'+(c?.champion?.theoryNumber?'（'+c.champion.theoryNumber+'）':'');
 $('lab-overall-best-label').textContent='総合歴代'+(c?.overallBest?.champion?.theoryNumber?'（'+c.overallBest.champion.theoryNumber+'）':'');
 $('lab-overall-period').textContent=c?.overallBest&&c.overallBest.sourceCommit!==c?.sourceCommit?'総合歴代は選定時点の集計結果を表示。':'';
 $('lab-previous-label').textContent="前回"+(c?.champion?.theoryNumber?"（"+c.champion.theoryNumber+"）":"");
 $('lab-best-label').textContent="歴代"+(c?.researchBest?.champion?.theoryNumber?"（"+c.researchBest.champion.theoryNumber+"）":"");
 $('lab-comparison-label').textContent=c?.label?(/^ラウンド\d+$/.test(c.label)?c.label+' 研究結果':c.label):'年度別回収率（集計待ち）';
 const champion=$('lab-champion');champion.replaceChildren();
 if(c?.champion){
  champion.append(node('div','最良理論 '+(c.champion.theoryNumber||'―')+' ｜ 研究評価 '+scoreText(c.champion.score),'lab-summary-title'),node('div',describe(c.champion)+' ｜ '+gate(c.gate)+(c.champion.spec?.family==='expanded'?' ｜ 本番適用準備中':'')));
 }else champion.textContent='研究理論はまだ集計されていません。';
 if(c){
  const ys=Object.keys(c.baseline||{}).sort((a,b)=>Number(a)-Number(b));
  const previous=c.champion,previousBase=c.baseline||{},best=c.researchBest?.champion||c.champion, bestBase=c.researchBest?.baseline||c.baseline, overall=c.overallBest?.champion,overallBase=c.overallBest?.baseline||{};
  const research=ys.filter(y=>Number(y)>=2022&&Number(y)<=2024),validation=ys.filter(y=>Number(y)>=2025);
  const periods=[...research.map(y=>[y,[y],false,b]),['研究期間',research,true,b],...validation.map(y=>[y,[y],false,v]),['判定期間',validation,false,v],['全年度',ys,false,v]];
  for(const [label,subset,official,target] of periods){
   if(!subset.length)continue;
   const bw=overallROI(subset,c.baseline,'win'),bt=overallROI(subset,c.baseline,'tri');
   const values=(theory,base)=>{
    const records=theory?.yearly;
    const w=overallROI(subset,records,'win'),t=overallROI(subset,records,'tri');
    const sc=official&&Number.isFinite(theory?.score)?theory.score:periodScore(subset,records,base);
    return [compare(w,overallROI(subset,base,'win')),compare(t,overallROI(subset,base,'tri')),scoreText(sc)];
   };
   row(target,[label,pct(bw),pct(bt),Number.isFinite(bw)&&Number.isFinite(bt)?'0.00':'―',...values(previous,previousBase),...(target===b?values(best,bestBase):values(overall,overallBase))]);
   if(subset.length>1)target.lastElementChild.style.fontWeight='700';
  }
  if(!b.children.length)empty(b,10,'集計待ち');
  if(!v.children.length)empty(v,10,'集計待ち');
 }else{empty(b,10,'集計待ち');empty(v,10,'集計待ち');}
 renderCandidates();
 renderHistory();chart([...(d.history||[])].sort((a,b)=>a.round-b.round));
 renderAdoption(d);
 renderPeriods(d);
 renderRawRacing(d);
 const prod=$('lab-production');prod.replaceChildren();const events=d.production?.events||[];prod.append(node('p',events.length?'直近の変更：'+(events.at(-1).event==='promote'?'本番採用':'旧理論へ復帰')+' / '+(events.at(-1).theoryNumber||events.at(-1).id)+' / 適用開始 '+events.at(-1).effectiveDate:'現行：unified-d3-main-v1（新理論採用待ち）'));if(events.length)for(const e of [...events].reverse())prod.append(node('p',e.effectiveDate+' ｜ '+(e.event==='promote'?'本番採用':'旧理論へ復帰')+' ｜ '+(e.theoryNumber||e.id),'lab-note'));
}
async function refresh(){if(busy)return;busy=true;try{const r=await fetch('./data/logic-lab.json?v='+Date.now(),{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);const d=await r.json();if(d.version!==1)throw Error('schema');render(d);}catch(e){if(!data){$('lab-load-status').hidden=false;$('lab-load-status').textContent='研究データを取得できませんでした。自動で再取得します。';}else{$('lab-status').title='最新データの取得に失敗しました。直前の取得内容を表示中です。';}}finally{busy=false;}}
$('lab-more').addEventListener('click',()=>{showAll=!showAll;renderCandidates();});$('lab-history-more').addEventListener('click',()=>{showAllHistory=!showAllHistory;renderHistory();});refresh();setInterval(refresh,60000);

window.addEventListener('resize',()=>{if(data)chart([...(data.history||[])].sort((a,b)=>a.round-b.round));});
