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
function renderCandidates(){const b=$('lab-candidates');b.replaceChildren();const list=data?.comparison?.candidates||[],years=Object.keys(data?.comparison?.baseline||{});if(!list.length)empty(b,6,'理論の全年度検証を待っています');else list.slice(0,showAll?list.length:3).forEach((c,i)=>row(b,[i+1,c.theoryNumber||'―',{t:describe(c),c:'lab-left'},scoreText(c.score),pct(overallROI(years,c.yearly,'win')),pct(overallROI(years,c.yearly,'tri'))]));$('lab-more').hidden=list.length<=3;$('lab-more').textContent=showAll?'上位3件のみ表示':'すべて表示（'+list.length+'件）';}
function chart(history){
 const host=$('lab-chart');host.replaceChildren();
 if(!history.length){host.append(node('p','継続研究のラウンド1集計後に表示します。','lab-note'));return;}
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
 const width=Math.max(280,Math.round(host.clientWidth||640)),left=42,right=width-14;
 svg.setAttribute('viewBox',`0 0 ${width} 210`);svg.setAttribute('role','img');svg.setAttribute('aria-label','検証期間の単勝・三連単回収率推移');
 const add=(tag,attrs,t)=>{let e=document.createElementNS(ns,tag);for(let [k,v] of Object.entries(attrs))e.setAttribute(k,v);if(t!=null)e.textContent=t;svg.append(e);return e;};
 const values=history.flatMap(h=>[h.champion?.check?.winROI,h.champion?.check?.triROI]).filter(Number.isFinite);
 const min=40,max=120;
 const x=i=>left+(history.length===1?(right-left)/2:i*(right-left)/(history.length-1)),y=v=>175-(v-min)/(max-min)*145;
 for(let i=0;i<=4;i++){const v=max-i*20;add('line',{x1:left,y1:y(v),x2:right,y2:y(v),stroke:'#dce3df'});add('text',{x:left-5,y:y(v)+4,'text-anchor':'end',fill:'#65716a','font-size':10},v.toFixed(0)+'%');}
 const defs=add('defs',{}),clip=document.createElementNS(ns,'clipPath'),rect=document.createElementNS(ns,'rect');
 clip.setAttribute('id','lab-roi-clip');rect.setAttribute('x',left-4);rect.setAttribute('y',30);rect.setAttribute('width',right-left+8);rect.setAttribute('height',145);clip.append(rect);defs.append(clip);
 const series=[['winROI','#174c35'],['triROI','#b3261e']];
 for(const [key,color] of series){const pts=history.map((h,i)=>[x(i),h.champion?.check?.[key]]).filter(p=>Number.isFinite(p[1]));if(pts.length>1)add('polyline',{points:pts.map(p=>p[0]+','+y(p[1])).join(' '),fill:'none',stroke:color,'stroke-width':2,'clip-path':'url(#lab-roi-clip)'});for(const p of pts)add('circle',{cx:p[0],cy:y(p[1]),r:3,fill:color,'clip-path':'url(#lab-roi-clip)'});}
 const stride=Math.max(1,Math.ceil(history.length/Math.max(4,Math.floor((right-left)/55))));
 history.forEach((h,i)=>{if(i%stride===0||i===history.length-1)add('text',{x:x(i),y:192,'text-anchor':'middle',fill:'#65716a','font-size':10},h.round);});
 host.append(svg);const legend=node('div',null,'lab-chart-legend');legend.append(node('span','● 単勝'),node('span','● 三連単'));legend.children[0].style.color='#174c35';legend.children[1].style.color='#b3261e';host.append(legend);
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
 const s=d.shadow,summary=$('lab-adoption-status'),hist=$('lab-adoption-historical'),shadow=$('lab-shadow');
 summary.replaceChildren();hist.replaceChildren();shadow.replaceChildren();
 const historicalPassed=s?.historical?.passed===true;
 $('lab-prospective-section').hidden=!historicalPassed;
 const events=d.production?.events||[];
 $('lab-production-section').hidden=!events.length;
 const active=events.filter(e=>e.effectiveDate<=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())).at(-1);
 const productionText=active?(active.theoryNumber||active.id):'R0';
 const status={running:'検証中',promoted:'本番採用決定',not_qualified:'採用条件未達',superseded:'検証終了'}[s?.status]||'判定待ち';
 summary.append(node('div','検証対象理論 '+(s?.theoryNumber||s?.id||'―')+' ｜ 評価値 '+scoreText(s?.historicalScore)+' ｜ '+status,'lab-summary-title'),node('div','過去検証 '+(historicalPassed?'通過':s?.historical?.passed===false?'未通過':'未判定')+(historicalPassed?' ｜ 事前検証審査 '+fmt(s?.looks??0)+' / 3 回':'')+' ｜ 本番理論 '+productionText+(events.length?'':'（新理論未採用）')));
 if(s?.id&&d.comparison?.champion?.id&&s.id!==d.comparison.champion.id)summary.append(node('div','検証対象理論は最新の最良理論とは異なります。','lab-note'));
 hist.append(node('h2','過去データ検証'));
 const c=s?.historical?.checks||{},worst=s?.historical?.worstAnnualDelta;
 const results=s?.historicalResults||{};
 const pt=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'pt':'―';
 const roiText=period=>{
  const a=results[period]?.candidate;
  if(!a)return '―';
  return '単勝 '+pct(a.winROI)+' ／ 三連単 '+pct(a.triROI)+'\n制限後 '+pct(a.winCappedROI)+' ／ '+pct(a.triCappedROI);
 };
 const gainText=period=>{
  const a=results[period]?.candidate,b=results[period]?.baseline;
  if(!a||!b)return '―';
  return '単勝 '+pt(a.winROI-b.winROI)+' ／ 三連単 '+pt(a.triROI-b.triROI);
 };
 adoptionTable(hist,['評価項目','採用条件','結果','判定'],[
 ['研究期間（2022～2024年）の回収率','通常・高額配当制限とも単勝・三連単がR0以上',roiText('development'),decision(c.developmentBoth)],
 ['研究期間の改善幅','単勝・三連単のいずれかが5pt以上改善',gainText('development'),decision(c.developmentGain)],
 ['検証期間（2025年以降）の回収率','通常・高額配当制限とも単勝・三連単がR0以上',roiText('check'),decision(c.checkBoth)],
 ['検証期間の改善幅','単勝・三連単のいずれかが5pt以上改善',gainText('check'),decision(c.checkGain)],
 ['年度別安定性','最大悪化10pt以内',pt(worst),decision(c.annualStability)]
 ],'lab-historical-table');
 if(!historicalPassed)return;
 shadow.append(node('p',fmt(s?.dates??0)+'開催日・'+fmt(s?.races??0)+'レース ｜ 審査 '+fmt(s?.looks??0)+' / 3 回'));
 adoptionTable(shadow,['審査','開催日数','レース数','状態'],[[30,1000],[60,2000],[90,3000]].map(([days,races],i)=>[i+1,fmt(days),fmt(races),(s?.looks||0)>i?'審査済み':(s?.status==='promoted'||s?.status==='not_qualified'||s?.status==='superseded')?'終了':(s?.dates||0)>=days&&(s?.races||0)>=races?'審査待ち':'未到達']));
 const metrics=[['単勝','winROI'],['三連単','triROI'],['単勝（高額配当制限）','winCappedROI'],['三連単（高額配当制限）','triCappedROI']];
 const roi=node('div',null,'lab-adoption-part');shadow.append(roi);
 adoptionTable(roi,['回収率','本番理論','検証対象理論'],metrics.map(([label,key])=>[label,pct(s?.baseline?.[key]),compare(s?.candidate?.[key],s?.baseline?.[key])]));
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
 row(body,['検証期間','2025年以降（随時追加）','本番採用判定'+(years.length?' ／ 集計対象 '+years.join('・')+'年':'')]);
 row(body,['事前予想検証','選定後の未開催レース','将来の成績による採用判定']);
}
function renderHistory(){
 const hb=$('lab-history');hb.replaceChildren();const hist=[...(data?.history||[])].sort((a,b)=>b.round-a.round),more=$('lab-history-more');if(!hist.length)empty(hb,7,'継続研究の集計待ち');else hist.slice(0,showAllHistory?hist.length:3).forEach(h=>row(hb,[h.round,fmt(h.candidateCount),h.champion?.theoryNumber||'―',scoreText(h.champion?.score),pct(h.champion?.check?.winROI),pct(h.champion?.check?.triROI),h.champion?((data?.production?.events||[]).some(e=>e.event==='promote'&&e.id===h.champion.id)?'採用':'不採用'):'未判定']));
 more.hidden=hist.length<=3;more.textContent=showAllHistory?'最新3件のみ表示':'すべて表示（'+hist.length+'件）';more.setAttribute('aria-expanded',String(showAllHistory&&hist.length>3));
}
function render(d){
 data=d;$('lab-content').hidden=false;
 $('lab-status').textContent=(d.state==='waiting'?'次ラウンド開始待ち':d.state==='research'?'研究継続中（保存済み進捗）':'研究開始待ち')+' ｜ 最終保存 '+dt(d.checkpointAt)+' ｜ 公開 '+dt(d.publishedAt);
 replace('lab-kpis',kpi('ラウンド',fmt(d.round)),kpi('進捗',fmt(d.completedTasks)+' / '+fmt(d.totalTasks)),kpi('検証済み理論数（累計）',fmt(d.candidateEvaluations)),kpi('年度別検証数（累計）',fmt(d.candidateYearEvaluations)));
 const rbody=$('lab-rounds');rbody.replaceChildren();{
  const r=d.rounds.find(x=>x.round===d.round);
  row(rbody,[d.round,fmt(r?.candidateCount),'',r?.complete?'完了':r?'検証中':'開始待ち']);
  const cell=rbody.lastElementChild.children[2];
  const years=[...new Set((d.years?.length?d.years:[2022,2023,2024,2025,2026]).map(Number))].sort((a,b)=>a-b);
  const completed=new Set((r?.years||[]).map(y=>Number(y.year)));
  const steps=[...years.map(y=>[String(y),completed.has(y)||Boolean(r?.complete)]),['全年度',Boolean(r?.complete)]];
  steps.forEach(([label,done],i)=>{
   if(i)cell.append(node('span','・','lab-step-separator'));
   const step=node('span',label,done?'lab-step-done':'lab-step-pending');
   step.setAttribute('aria-label',label+(done?' 完了':' 未完了'));
   cell.append(step);
  });
 }
 const c=d.comparison,b=$('lab-yearly');b.replaceChildren();
 document.querySelectorAll('.lab-champion-number').forEach(th=>{th.textContent=c?.champion?.theoryNumber||'―';});
 $('lab-comparison-label').textContent=c?.label?(/^ラウンド\d+$/.test(c.label)?c.label+' 結果':c.label):'年度別回収率（集計待ち）';
 const champion=$('lab-champion');champion.replaceChildren();
 if(c?.champion){
  champion.append(node('div','最良理論 '+(c.champion.theoryNumber||'―')+' ｜ 評価値 '+scoreText(c.champion.score)+'（R0：0.00）','lab-summary-title'),node('div',describe(c.champion)+' ｜ '+gate(c.gate)+(c.champion.spec?.family==='expanded'?' ｜ 本番適用準備中':'')));
  champion.append(node('div','2022～2024年の評価値で選定。2025年以降の回収率が低下していても最良となる場合があります。本番採用は別途判定します。','lab-note'));
 }else champion.textContent='研究理論はまだ集計されていません。';
 if(c){const ys=Object.keys(c.baseline||{}).sort((a,b)=>Number(b)-Number(a));for(const y of ys){const base=c.baseline[y],cand=c.champion?.yearly?.[y];row(b,[y,pct(base?.winROI),compare(cand?.winROI,base?.winROI),pct(base?.triROI),compare(cand?.triROI,base?.triROI)]);}
 if(ys.length){
  for(const [label,subset] of [['研究期間（2022～2024年）',ys.filter(y=>Number(y)>=2022&&Number(y)<=2024)],['検証期間（2025年以降）',ys.filter(y=>Number(y)>=2025)],['全年度',ys]]){
   if(!subset.length)continue;
   const bw=overallROI(subset,c.baseline,'win'),bt=overallROI(subset,c.baseline,'tri'),cw=overallROI(subset,c.champion?.yearly,'win'),ct=overallROI(subset,c.champion?.yearly,'tri');
   row(b,[label,pct(bw),compare(cw,bw),pct(bt),compare(ct,bt)]);
   b.lastElementChild.style.fontWeight='700';
  }
 }else empty(b,5,'集計待ち');
 }else empty(b,5,'集計待ち');
 renderCandidates();
 renderHistory();chart([...(d.history||[])].sort((a,b)=>a.round-b.round));
 renderAdoption(d);
 renderPeriods(d);
 renderRawRacing(d);
 const prod=$('lab-production');prod.replaceChildren();const events=d.production?.events||[];prod.append(node('p',events.length?'直近の変更：'+(events.at(-1).event==='promote'?'本番採用':'旧理論へ復帰')+' / '+(events.at(-1).theoryNumber||events.at(-1).id)+' / 適用開始 '+events.at(-1).effectiveDate:'現行：unified-d3-main-v1（新理論採用待ち）'));if(events.length)for(const e of [...events].reverse())prod.append(node('p',e.effectiveDate+' ｜ '+(e.event==='promote'?'本番採用':'旧理論へ復帰')+' ｜ '+(e.theoryNumber||e.id),'lab-note'));
}
async function refresh(){if(busy)return;busy=true;$('reload').disabled=true;try{const r=await fetch('./data/logic-lab.json?v='+Date.now(),{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);const d=await r.json();if(d.version!==1)throw Error('schema');render(d);}catch(e){$('lab-status').textContent='研究データを取得できませんでした。'+(data?'直前の取得内容を表示中。':'公開後に再読み込みしてください。');}finally{busy=false;$('reload').disabled=false;}}
$('reload').addEventListener('click',refresh);$('lab-more').addEventListener('click',()=>{showAll=!showAll;renderCandidates();});$('lab-history-more').addEventListener('click',()=>{showAllHistory=!showAllHistory;renderHistory();});refresh();setInterval(refresh,60000);

window.addEventListener('resize',()=>{if(data)chart([...(data.history||[])].sort((a,b)=>a.round-b.round));});
