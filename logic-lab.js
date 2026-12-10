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
function periodScore(years,records){
 const win=overallROI(years,records,'win'),tri=overallROI(years,records,'tri');
 return Number.isFinite(win)&&Number.isFinite(tri)?(win+tri)/2:null;
}
function gate(x){return x===true?'回収率条件合格':x===false?'回収率条件不合格':'未判定';}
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
function renderCandidates(){const b=$('lab-candidates');b.replaceChildren();const list=data?.comparison?.candidates||[],years=Object.keys(data?.comparison?.baseline||{}).filter(y=>Number(y)<=2024);if(!list.length)empty(b,6,'理論の全年検証を待っています');else list.slice(0,showAll?list.length:3).forEach((c,i)=>row(b,[i+1,c.theoryNumber||'―',{t:describe(c),c:'lab-left'},pct(overallROI(years,c.yearly,'win')),pct(overallROI(years,c.yearly,'tri')),scoreText(c.score)]));$('lab-more').hidden=list.length<=3;$('lab-more').textContent=showAll?'上位3件のみ表示':'すべて表示（'+list.length+'件）';}
function chart(history){
 const host=$('lab-chart');host.replaceChildren();
 if(!history.length){host.append(node('p','継続研究のラウンド1集計後に表示します。','lab-note'));return;}
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
 const width=Math.max(280,Math.round(host.clientWidth||640)),left=42,right=width-22;
 svg.setAttribute('viewBox',`0 0 ${width} 210`);svg.setAttribute('role','img');svg.setAttribute('aria-label','研究評価・総合評価の推移。星印は新理論採用決定。');
 const add=(tag,attrs,t)=>{let e=document.createElementNS(ns,tag);for(let [k,v] of Object.entries(attrs))e.setAttribute(k,v);if(t!=null)e.textContent=t;svg.append(e);return e;};
 const values=history.flatMap(h=>[h.champion?.score,h.champion?.totalScore]).filter(Number.isFinite);
 const min=60,max=110;
 const x=i=>left+(history.length===1?(right-left)/2:i*(right-left)/(history.length-1)),y=v=>175-(v-min)/(max-min)*145;
 for(let i=0;i<=5;i++){const v=max-i*10;add('line',{x1:left,y1:y(v),x2:right,y2:y(v),stroke:'#dce3df'});add('text',{x:left-5,y:y(v)+4,'text-anchor':'end',fill:'#65716a','font-size':10},Number(v.toFixed(2)).toString());}
 add('text',{x:left,y:15,fill:'#65716a','font-size':10},'評価');
 const defs=add('defs',{}),clip=document.createElementNS(ns,'clipPath'),rect=document.createElementNS(ns,'rect');
 clip.setAttribute('id','lab-score-clip');rect.setAttribute('x',left-8);rect.setAttribute('y',30);rect.setAttribute('width',right-left+16);rect.setAttribute('height',145);clip.append(rect);defs.append(clip);
 const scoreColor='#315fba',totalColor='#9357a5';
 for(const [key,color] of [['score',scoreColor],['totalScore',totalColor]]){
  let points=[];
  const flush=()=>{if(points.length>1)add('polyline',{points:points.join(' '),fill:'none',stroke:color,'stroke-width':2,'stroke-linejoin':'round','clip-path':'url(#lab-score-clip)'});points=[];};
  history.forEach((h,i)=>{const v=h.champion?.[key];if(Number.isFinite(v))points.push(x(i)+','+y(v));else flush();});flush();
 }
 const events=data?.production?.events||[];
 history.forEach((h,i)=>{
  if(!Number.isFinite(h.champion?.totalScore)||h.champion.totalScore<min||h.champion.totalScore>max)return;
  if(!events.some(e=>e.event==='promote'&&Number(e.reason?.round)===Number(h.round)&&e.id===h.champion?.id))return;
  const star=add('text',{x:x(i),y:y(h.champion.totalScore)+4,'text-anchor':'middle',fill:totalColor,stroke:'var(--bg, #fff)','stroke-width':2,'paint-order':'stroke','font-size':15},'★');
  const title=document.createElementNS(ns,'title');title.textContent='R'+h.round+' 採用 '+scoreText(h.champion.totalScore);star.append(title);
 });
 const stride=Math.max(1,Math.ceil(history.length/Math.max(4,Math.floor((right-left)/55))));
 history.forEach((h,i)=>{if(i%stride===0||i===history.length-1)add('text',{x:x(i),y:192,'text-anchor':'middle',fill:'#65716a','font-size':10},h.round);});
 host.append(svg);const legend=node('div',null,'lab-chart-legend');legend.append(node('span','━ 研究評価'),node('span','━ 総合評価'),node('span','★ 採用'));legend.children[0].style.color=scoreColor;legend.children[1].style.color=totalColor;legend.children[2].style.color=totalColor;host.append(legend);
 if(values.some(v=>v<min||v>max))host.append(node('p','60～110の範囲外の評価値は履歴表で確認できます。','lab-note'));
}
function adoptionTable(host,headers,rows,tableClass){
 const wrap=node('div',null,'lab-scroll'),table=node('table'),head=node('thead'),tr=node('tr'),body=node('tbody');
 if(tableClass)table.className=tableClass;
 headers.forEach(label=>tr.append(node('th',label)));head.append(tr);table.append(head,body);
 rows.forEach(cells=>row(body,cells));wrap.append(table);host.append(wrap);
}
function decision(v){return {t:v===true?'合格':v===false?'不合格':'未判定',c:v===true?'lab-up':v===false?'lab-down':''};}
function renderAdoption(d){
 const s=d.shadow,summary=$('lab-adoption-status'),hist=$('lab-adoption-historical');
 summary.replaceChildren();hist.replaceChildren();
 const events=d.production?.events||[];
 $('lab-production-section').hidden=!events.length;
 const active=events.filter(e=>e.effectiveDate<=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())).at(-1);
 const chosen=events.at(-1)||active;
 const productionText=chosen&&chosen.id!=='unified-d3-main-v1'?(chosen.theoryNumber||chosen.id):'R0';
 const allYears=Object.keys(d.comparison?.baseline||{}),validationYears=allYears.filter(y=>Number(y)>=2025);
 const productionScore=periodScore(validationYears,d.comparison?.adopted?.yearly);
 const selectedScore=periodScore(validationYears,d.comparison?.champion?.yearly);
 const status={promoted:'採用',adopted:'採用',not_qualified:'不採用',implementation_pending:'不採用（本番適用準備中）',pending:'判定保留',comparison_pending:'判定保留（採用理論の再評価待ち）',previously_adopted:'不採用（再採用対象外）'}[s?.status]||'判定待ち';
 const grid=node('div',null,'lab-adoption-summary-grid');
 const pending=chosen&&chosen.eventId!==d.production?.replay?.eventId;
 const appendSummary=(label,score,total,tail,bold=false)=>{
  [label,'｜','判定評価 '+scoreText(score),'｜','総合評価 '+scoreText(total),tail?'｜':'',tail||''].forEach((value,i)=>{
   const cell=node('span',value,bold?'lab-summary-title':null);
   if(i===6)cell.classList.add('lab-adoption-summary-tail');
   grid.append(cell);
  });
 };
 appendSummary('選出理論 '+(d.comparison?.champion?.theoryNumber||s?.theoryNumber||'―'),selectedScore,periodScore(allYears,d.comparison?.champion?.yearly),status,true);
 appendSummary('採用理論 '+productionText,productionScore,periodScore(allYears,d.comparison?.adopted?.yearly),pending?'本番反映準備中':'');
 summary.append(grid);
 if(s?.id&&d.comparison?.champion?.id&&s.id!==d.comparison.champion.id)summary.append(node('div','判定対象は最新の選出理論とは異なります。','lab-note'));
 hist.append(node('h2','判定結果'));
 const h=s?.historical||{},c=h.checks||{};
 const count=v=>Number.isInteger(v)?v+'年':'―';
 const years=Object.keys(d.comparison?.baseline||{}),records=d.comparison?.champion?.yearly||{};
 const meets80=kind=>{
  if(!years.length||!s||s.id!==d.comparison?.champion?.id||h.yearCount!==years.length)return null;
  const values=years.map(y=>records[y]?.[kind+'ROI']);
  return values.every(Number.isFinite)?values.filter(v=>v>=80).length:null;
 };
 adoptionTable(hist,['判定条件','基準','結果','判定'],[
 ['判定評価が採用理論を上回る',scoreText(h.incumbentCheckScore),scoreText(h.checkScore),decision(c.checkImprovement)],
 ['研究評価が採用理論を上回る年が過半数ある',count(h.researchMajority),count(h.researchWins),decision(c.researchMajority)],
 ['総合評価が採用理論を上回る年が過半数ある',count(h.overallMajority),count(h.overallWins),decision(c.overallMajority)],
 ['単勝が全ての年で80%以上ある',count(years.length||null),count(meets80('win')),decision(c.winMinimum)],
 ['三連単が全ての年で80%以上ある',count(years.length||null),count(meets80('tri')),decision(c.triMinimum)]
 ],'lab-historical-table');
}

function renderRawRacing(d){
 const host=$('lab-raw-racing');host.replaceChildren();
 $('lab-raw-status').textContent='';
 const coverage=d.rawRacing?.coverage,report=d.rawRacing?.research;
 if(!coverage){host.append(node('p','競走データ取得・照合中。','lab-note'));return;}
 const entries=Object.entries(coverage.years||{}).sort((a,b)=>Number(b[0])-Number(a[0]));
 $('lab-raw-status').textContent='最終取得 '+dt(coverage.updatedAt);
 adoptionTable(host,['年','対象レース','全項目取得','一部取得','未取得'],entries.map(([year,v])=>[year,fmt(v.expected),fmt(v.complete),fmt(v.acquired-v.complete),fmt(v.expected-v.acquired)]));
 host.append(node('p','取得元：'+Object.keys(coverage.sources||{}).join('・'),'lab-note'));
 if(d.round>=109)return;
 if(!report){host.append(node('p','生データモデルの検証結果は集計待ちです。','lab-note'));return;}
 const part=node('div',null,'lab-adoption-part');host.append(part);
 part.append(node('h2','指数算出・生データ・融合研究（試験研究）'));
 const sourceNames={raw:'生データ',recalculated:'再算出指数',hybrid:'生データ＋再算出指数',existing:'既存指数', 'index-blend':'既存指数＋再算出指数',full:'全情報融合'};
 if(report.champion?.config)part.append(node('p','最良理論の情報源：'+(sourceNames[report.champion.config.source||'raw']||'―')+' ｜ 今回の探索：'+(sourceNames[report.lastSource]||'―')));
 if(report.round)part.append(node('p','ラウンド '+fmt(report.round)+' ｜ 検証済み理論数（累計） '+fmt(report.evaluatedTotal)+' ｜ 最良理論の評価値 '+scoreText(report.champion?.development?(report.champion.development.winROI+report.champion.development.triROI)/2:null)));
 adoptionTable(part,['年','検証レース','過去走情報あり','単勝 R0','単勝 最良','三連単 R0','三連単 最良'],Object.entries(report.years||{}).sort((a,b)=>Number(b[0])-Number(a[0])).map(([year,v])=>[year,fmt(v.races),pct(v.runners?100*v.rawHistoryRunners/v.runners:null),pct(v.baseline?.winROI),pct(v.raw_probability?.winROI),pct(v.baseline?.triROI),pct(v.raw_probability?.triROI)]));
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
 const hb=$('lab-history');hb.replaceChildren();const hist=[...(data?.history||[])].sort((a,b)=>b.round-a.round),more=$('lab-history-more');if(!hist.length)empty(hb,9,'継続研究の集計待ち');else hist.slice(0,showAllHistory?hist.length:3).forEach(h=>row(hb,[h.round,fmt(h.candidateCount),h.champion?.theoryNumber||'―',pct(overallROI(Object.keys(h.champion?.yearly||{}),h.champion?.yearly,'win')),pct(overallROI(Object.keys(h.champion?.yearly||{}),h.champion?.yearly,'tri')),scoreText(h.champion?.score),scoreText(periodScore(Object.keys(h.champion?.yearly||{}).filter(y=>Number(y)>=2025),h.champion?.yearly)),scoreText(h.champion?.totalScore),['promoted','adopted'].includes(h.adoptionStatus)?'採用':['not_qualified','implementation_pending','previously_adopted'].includes(h.adoptionStatus)?'不採用':['pending','comparison_pending'].includes(h.adoptionStatus)?'保留':'未判定']));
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
 // The first unfinished stage is the current stage while research is alive.
 // Saved checkpoints certify completion; stopped research has no active stage.
 const cells=Array.from($('lab-rounds')?.firstElementChild?.children||[]).slice(2);
 let marked=false;
 for(const cell of cells){
  const done=cell.classList.contains('lab-step-done');
  const active=alive&&!done&&!marked;
  if(active)marked=true;
  cell.className=done?'lab-step-done':active?'lab-step-active':'lab-step-pending';
  cell.setAttribute('aria-label',cell.textContent+(done?' 完了':active?' 実施中':' 未完了'));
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
 $('lab-comparison-periods').textContent='研究期間：2022/01/01～2024/12/31'+(c?.adopted&&!c.adopted.sameSnapshot?' ｜ 採用理論は採用時の集計結果（再評価待ち）':'');
 $('lab-validation-period').textContent='判定期間：2025/01/01～'+(end?end.replaceAll('-','/'):'集計対象末日未確認');
 $('lab-validation-best-label').textContent='選出'+(c?.champion?.theoryNumber?'（'+c.champion.theoryNumber+'）':'');
 $('lab-overall-best-label').textContent='最高'+(c?.validationBest?.champion?.theoryNumber?'（'+c.validationBest.champion.theoryNumber+'）':'');
 $('lab-validation-adopted-label').textContent='採用'+(c?.adopted?.theoryNumber?'（'+c.adopted.theoryNumber+'）':'');
 $('lab-research-highest-label').textContent='最高'+(c?.researchBest?.champion?.theoryNumber?'（'+c.researchBest.champion.theoryNumber+'）':'');
 $('lab-overall-period').textContent=c?.validationBest&&c.validationBest.sourceCommit!==c?.sourceCommit?'最高理論は記録時点の判定期間の集計結果を表示。':'';
 $('lab-previous-label').textContent="選出"+(c?.champion?.theoryNumber?"（"+c.champion.theoryNumber+"）":"");
 $('lab-best-label').textContent="採用"+(c?.adopted?.theoryNumber?"（"+c.adopted.theoryNumber+"）":"");
 $('lab-comparison-label').textContent=c?.label?(/^ラウンド\d+$/.test(c.label)?c.label+' 研究結果':c.label):'年別回収率（集計待ち）';
 const champion=$('lab-champion');champion.replaceChildren();
 if(c?.champion){
  champion.append(node('div','選出理論 '+(c.champion.theoryNumber||'―')+' ｜ 研究評価 '+scoreText(c.champion.score),'lab-summary-title'),node('div',describe(c.champion)+(c.champion.spec?.family==='expanded'?' ｜ 本番適用準備中':'')));
 }else champion.textContent='研究理論はまだ集計されていません。';
 if(c){
  const ys=Object.keys(c.baseline||{}).sort((a,b)=>Number(a)-Number(b));
  const previous=c.champion,adopted=c.adopted,researchBest=c.researchBest?.champion,validationBest=c.validationBest?.champion;
  const research=ys.filter(y=>Number(y)>=2022&&Number(y)<=2024),validation=ys.filter(y=>Number(y)>=2025);
  const periods=[...research.map(y=>[y,[y],false,b]),['研究期間',research,true,b],...validation.map(y=>[y,[y],false,v]),['判定期間',validation,false,v],['全年',ys,false,v]];
  for(const [label,subset,official,target] of periods){
   if(!subset.length)continue;
   const values=(theory,isAdopted=false)=>{
    const records=theory?.yearly,base=adopted?.yearly;
    const w=overallROI(subset,records,'win'),t=overallROI(subset,records,'tri');
    const sc=periodScore(subset,records);
    const baseScore=periodScore(subset,base);
    const scoreCell=!isAdopted&&subset.length>1?{...compare(sc,baseScore),t:scoreText(sc)}:scoreText(sc);
    return [isAdopted?pct(w):compare(w,overallROI(subset,base,'win')),isAdopted?pct(t):compare(t,overallROI(subset,base,'tri')),scoreCell];
   };
   row(target,[label,...values(previous),...values(target===b?researchBest:validationBest),...values(adopted,true)]);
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
