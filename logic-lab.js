'use strict';
const $=id=>document.getElementById(id);
const fmt=n=>n==null||!Number.isFinite(Number(n))?'―':Number(n).toLocaleString('ja-JP');
const pct=n=>n==null||!Number.isFinite(Number(n))?'―':Number(n).toFixed(2)+'%';
const dt=x=>x?new Date(x).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo',hour12:false}):'―';
const node=(tag,t,cls)=>{const e=document.createElement(tag);if(t!=null)e.textContent=t;if(cls)e.className=cls;return e;};
const replace=(id,...items)=>$(id).replaceChildren(...items);
function row(body,cells){const tr=node('tr');for(const v of cells){tr.append(node('td',typeof v==='object'?v.t:v,typeof v==='object'?v.c:null));}body.append(tr);}
function empty(body,n,msg){const tr=node('tr');const td=node('td',msg);td.colSpan=n;tr.append(td);body.append(tr);}
const compare=(a,b)=>({t:pct(a),c:a==null||b==null?'':a>b?'lab-up':a<b?'lab-down':''});
function gate(x){return x===true?'過去検証基準通過':x===false?'未通過':'未判定';}
function describe(c){
 if(!c)return '未選定';
 const s=c.spec||{};
 const fam={index:'指数モデル',components:'個別成分モデル',market:'市場情報モデル',ensemble:'複合モデル',independent:'独立モデル'}[s.family]||s.family||'モデル';
 const main={policy:'D3',prob:'勝率',win:'勝率',edge:'期待値',value:'期待値',balanced:'バランス',direct:'直接収益推定',formula:'進化式'}[s.main]||s.main||'―';
 return [fam,s.danger?'危険馬除外':'危険馬除外なし','本命 '+main,s.second!=null?'対抗 '+s.second:null,s.other!=null?'相手 '+s.other:null,s.tri!=null?'三連単 '+s.tri:null,s.delta!=null?'選定頭数 '+(s.delta>0?'+':'')+s.delta:null,s.grammar?'進化理論 '+(s.pairMode==='joint'?'組合せ評価':'独立評価'):null,s.pool||null].filter(Boolean).join(' / ');
}
let data=null,showAll=false,busy=false;
function kpi(label,value){const div=node('div',null,'lab-kpi');div.append(node('span',label),node('strong',value));return div;}
function renderCandidates(){const b=$('lab-candidates');b.replaceChildren();const list=data?.comparison?.candidates||[];if(!list.length)empty(b,6,'候補の全年度検証を待っています');else list.slice(0,showAll?list.length:10).forEach((c,i)=>row(b,[i+1,{t:describe(c),c:'lab-left'},pct(c.development?.winROI),pct(c.development?.triROI),pct(c.check?.winROI),pct(c.check?.triROI)]));$('lab-more').hidden=list.length<=10;$('lab-more').textContent=showAll?'上位10件のみ表示':'すべて表示（'+list.length+'件）';}
function chart(history){
 const host=$('lab-chart');host.replaceChildren();
 if(!history.length){host.append(node('p','継続研究の第1ラウンド集計後に表示します。','lab-note'));return;}
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
 svg.setAttribute('viewBox','0 0 640 210');svg.setAttribute('role','img');svg.setAttribute('aria-label','確認期間の単勝・三連単回収率推移');
 const add=(tag,attrs,t)=>{let e=document.createElementNS(ns,tag);for(let [k,v] of Object.entries(attrs))e.setAttribute(k,v);if(t!=null)e.textContent=t;svg.append(e);return e;};
 const values=history.flatMap(h=>[h.champion?.check?.winROI,h.champion?.check?.triROI]).filter(Number.isFinite);
 const max=Math.max(100,Math.ceil(Math.max(...values,0)/25)*25);
 const x=i=>45+(history.length===1?280:i*560/(history.length-1)),y=v=>175-v/max*145;
 for(let i=0;i<=4;i++){const v=max*i/4;add('line',{x1:45,y1:y(v),x2:605,y2:y(v),stroke:'#dce3df'});add('text',{x:40,y:y(v)+4,'text-anchor':'end',fill:'#65716a','font-size':10},v.toFixed(0)+'%');}
 const series=[['winROI','#174c35'],['triROI','#b3261e']];
 for(const [key,color] of series){const pts=history.map((h,i)=>[x(i),h.champion?.check?.[key]]).filter(p=>Number.isFinite(p[1]));if(pts.length>1)add('polyline',{points:pts.map(p=>p[0]+','+y(p[1])).join(' '),fill:'none',stroke:color,'stroke-width':2});for(const p of pts)add('circle',{cx:p[0],cy:y(p[1]),r:3,fill:color});}
 const stride=Math.max(1,Math.ceil(history.length/8));
 history.forEach((h,i)=>{if(i%stride===0||i===history.length-1)add('text',{x:x(i),y:192,'text-anchor':'middle',fill:'#65716a','font-size':10},h.epoch+'-'+h.round);});
 host.append(svg);const legend=node('div',null,'lab-chart-legend');legend.append(node('span','● 単勝'),node('span','● 三連単'));legend.children[0].style.color='#174c35';legend.children[1].style.color='#b3261e';host.append(legend);
}
function render(d){
 data=d;$('lab-content').hidden=false;
 $('lab-status').textContent=(d.state==='waiting'?'研究一巡・次世代開始待ち':d.state==='research'?'研究継続中（保存済み進捗）':'研究開始待ち')+' ｜ 最終保存 '+dt(d.checkpointAt)+' ｜ 公開 '+dt(d.publishedAt);
 replace('lab-kpis',kpi('研究世代',fmt(d.epoch)),kpi('ラウンド',fmt(d.round)+' / '+fmt(d.maxRounds)),kpi('全年度検証済み候補（累計）',fmt(d.candidateEvaluations)),kpi('候補×年度の検証数（累計）',fmt(d.candidateYearEvaluations)));
 $('lab-progress').max=Math.max(1,d.totalTasks);$('lab-progress').value=d.completedTasks;$('lab-progress-label').textContent=fmt(d.completedTasks)+' / '+fmt(d.totalTasks)+' 処理';
 const rbody=$('lab-rounds');rbody.replaceChildren();for(let i=1;i<=d.maxRounds;i++){let r=d.rounds.find(x=>x.round===i);row(rbody,[i,fmt(r?.candidateCount),(r?.years||[]).map(y=>y.year).join('・')||'―',r?.complete?'完了':r?'検証中': '未開始']);}
 const c=d.comparison,b=$('lab-yearly');b.replaceChildren();
 $('lab-comparison-label').textContent=c?.label||'全年度集計待ち';
 $('lab-champion').textContent=c?.champion?'最有力候補：'+describe(c.champion)+' ｜ '+gate(c.gate)+' ｜ '+((d.production?.events||[]).some(e=>e.event==='promote'&&e.id===c.champion.id)?'昇格履歴あり':'本番未採用'):'研究候補はまだ集計されていません。';
 if(c){const ys=Object.keys(c.baseline||{}).sort((a,b)=>Number(b)-Number(a));for(const y of ys){const base=c.baseline[y],cand=c.champion?.yearly?.[y];row(b,[y,pct(base?.winROI),compare(cand?.winROI,base?.winROI),pct(base?.triROI),compare(cand?.triROI,base?.triROI)]);}}else empty(b,5,'集計待ち');
 renderCandidates();
 const hb=$('lab-history');hb.replaceChildren();const hist=d.history||[];if(!hist.length)empty(hb,5,'継続研究の集計待ち');else [...hist].reverse().forEach(h=>row(hb,[h.epoch+'-'+h.round,fmt(h.candidateCount),pct(h.champion?.check?.winROI),pct(h.champion?.check?.triROI),gate(h.champion?.gate)]));chart([...hist].sort((a,b)=>a.epoch-b.epoch||a.round-b.round));
 const s=d.shadow;const shadow=$('lab-shadow');shadow.replaceChildren();if(!s){shadow.append(node('p','事前検証候補の確定待ち。'));}else{shadow.append(node('p','候補 '+s.id+' ｜ '+fmt(s.dates)+'開催日・'+fmt(s.races)+'レース ｜ '+(s.enoughForReview?'レビュー条件到達':'検証中')));const wrap=node('div',null,'lab-scroll'),table=node('table'),body=node('tbody');row(body,['比較','単勝','三連単']);row(body,['本番',pct(s.baseline?.winROI),pct(s.baseline?.triROI)]);row(body,['候補',pct(s.candidate?.winROI),pct(s.candidate?.triROI)]);table.append(body);wrap.append(table);shadow.append(wrap);if(s.historical)shadow.append(node('p','過去検証条件：'+(s.historical.passed?'通過':'未通過')+' ｜ 事前検証判定 '+fmt(s.looks)+' / 3 回','lab-note'));}
 const prod=$('lab-production');prod.replaceChildren();const events=d.production?.events||[];prod.append(node('p',events.length?'直近の変更：'+events.at(-1).event+' / '+events.at(-1).id+' / 適用開始 '+events.at(-1).effectiveDate:'現行：unified-d3-main-v1（昇格待ち）'));if(events.length)for(const e of [...events].reverse())prod.append(node('p',e.effectiveDate+' ｜ '+(e.event==='promote'?'昇格':'旧版へ復帰')+' ｜ '+e.id,'lab-note'));
}
async function refresh(){if(busy)return;busy=true;$('reload').disabled=true;try{const r=await fetch('./data/logic-lab.json?v='+Date.now(),{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);const d=await r.json();if(d.version!==1)throw Error('schema');render(d);}catch(e){$('lab-status').textContent='研究データを取得できませんでした。'+(data?'直前の取得内容を表示中。':'公開後に再読み込みしてください。');}finally{busy=false;$('reload').disabled=false;}}
$('reload').addEventListener('click',refresh);$('lab-more').addEventListener('click',()=>{showAll=!showAll;renderCandidates();});refresh();setInterval(refresh,60000);
