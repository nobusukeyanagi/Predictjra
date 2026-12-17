'use strict';
const $=id=>document.getElementById(id);
const fmt=n=>n==null||!Number.isFinite(Number(n))?'―':Number(n).toLocaleString('ja-JP');
const pct=n=>n==null||!Number.isFinite(Number(n))?'―':Number(n).toFixed(2)+'%';
const scoreText=n=>Number.isFinite(n)?n.toFixed(2):'―';
const dt=x=>x?new Date(x).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).replace(', ',' '):'―';
const node=(tag,t,cls)=>{const e=document.createElement(tag);if(t!=null)e.textContent=t;if(cls)e.className=cls;return e;};
const replace=(id,...items)=>$(id).replaceChildren(...items);
function row(body,cells,rowClass){
 const tr=node('tr',null,rowClass);
 for(const value of cells){
  const cell=value&&typeof value==='object'?value:{t:value};
  const td=node('td',cell.t,cell.c);
  if(cell.content)td.append(cell.content);
  tr.append(td);
 }
 body.append(tr);
}
function empty(body,n,msg){
 const tr=node('tr'),td=node('td',msg);
 td.colSpan=n;tr.append(td);body.append(tr);
}
const comparisonClass=(a,b)=>a==null||b==null?'':a>b?'lab-up':a<b?'lab-down':'';
const theoryHeading=(label,theory)=>label+(theory?.theoryNumber?'（'+theory.theoryNumber+'）':'');
function setToggleLabel(button,label){
 button.textContent=label;
 button.setAttribute('aria-label',label+'。クリックで表示を切替');
}
// The dashboard publishes the research policy; defaults support older snapshots.
const validationStart=d=>d?.periods?.validationStartYear??2025;
const isResearchYear=(y,d)=>Number(y)<validationStart(d);
const isValidationYear=(y,d)=>Number(y)>=validationStart(d);
// Overall ROI is total payout divided by total stake, not a mean of annual percentages.
function overallROI(years, records, type){
 let stake=0,payout=0;
 for(const y of years){
  const r=records?.[y],w=r?.[type+'Stake'],roi=r?.[type+'ROI'];
  if(!Number.isFinite(w)||w<0||!Number.isFinite(roi))return null;
  if(w===0)continue;
  stake+=w;payout+=w*roi/100;
 }
 return stake>0?100*payout/stake:null;
}
function periodScore(years,records){
 const win=overallROI(years,records,'win'),tri=overallROI(years,records,'tri');
 return Number.isFinite(win)&&Number.isFinite(tri)?(win+tri)/2:null;
}
// Shared evaluation metadata for the distribution, sort columns and historical best.
const EVALUATIONS={
 research:{label:'研究評価',column:2,best:'researchBest',next:'validation'},
 validation:{label:'判定評価',column:3,best:'validationBest',next:'overall'},
 overall:{label:'総合評価',column:4,best:'overallBest',next:'research'}
};
const COLUMN_METRICS=Object.fromEntries(Object.entries(EVALUATIONS).map(([key,value])=>[value.column,key]));
const CHART_COLORS={teal:'#218477',blue:'#3268B4',purple:'#975589',indigo:'#465CB5',magenta:'#A34E85',ochre:'#B58A24'};
const RESEARCH_GROUPS=[['selection-evolve','既存進化',CHART_COLORS.teal],['selection-explore','既存探索',CHART_COLORS.indigo],['index-evolve','拡張進化',CHART_COLORS.magenta],['index-explore','拡張探索',CHART_COLORS.ochre]];
const RENEWAL_GROUPS=[['maintain','継承',CHART_COLORS.teal],['improve','進化',CHART_COLORS.indigo],['explore','探索',CHART_COLORS.magenta]];
const ALLOCATION_GROUPS=[...RENEWAL_GROUPS.slice(0,2),['cultivate','育成',CHART_COLORS.magenta],['explore','探索',CHART_COLORS.ochre]];
const ALL_RESEARCH_GROUPS=[...RESEARCH_GROUPS,...ALLOCATION_GROUPS];
const RESEARCH_CATEGORY_LABELS=Object.fromEntries(ALL_RESEARCH_GROUPS.map(([key,label])=>[key,label]));
const RESEARCH_CATEGORY_COLORS=Object.fromEntries(ALL_RESEARCH_GROUPS.map(([key,,color])=>[key,color]));
const groupsFor=d=>{const rows=d?.comparison?.candidates||[];return rows.some(c=>c.ruleLabel||c.category==='cultivate')?ALLOCATION_GROUPS.filter(([key])=>rows.some(c=>c.category===key)):rows.some(c=>RENEWAL_GROUPS.some(([key])=>key===c.category))?RENEWAL_GROUPS:RESEARCH_GROUPS;};
let data=null,showAll=false,historyMode=0,busy=false,distributionMetric='research',candidateSort={column:EVALUATIONS.research.column,direction:-1};
function kpi(label,value){const div=node('div',null,'lab-kpi');div.append(node('span',label),node('strong',value));return div;}
const CANDIDATE_ROLE_LABELS={score:'高評価',stability:'安定性',expansion:'独自性'};
const CANDIDATE_RULE_GROUP_LABELS={maintain:'継承',improve:'進化',deepen:'深化',explore:'探索'};
function candidateMetric(c,d,metric){
 const comparison=d.comparison||{};
 const allYears=Object.keys(comparison.baseline||{});
 const years=(comparison.validationYears||allYears.filter(y=>isValidationYear(y,d))).map(String);
 return metric==='validation'?periodScore(years,c.yearly):metric==='overall'?(Number.isFinite(c.totalScore)?c.totalScore:periodScore(allYears,c.yearly)):c.score;
}
// Preserve original order as a stable tie-breaker, not as the displayed rank.
function candidateEntries(d){
 return (d?.comparison?.candidates||[]).map((c,i)=>({
  c,values:[
   i+1,c.theoryNumber||null,
   candidateMetric(c,d,'research'),candidateMetric(c,d,'validation'),candidateMetric(c,d,'overall'),
   RESEARCH_CATEGORY_LABELS[c.modelGroup||c.category]||null,CANDIDATE_ROLE_LABELS[c.modelRole]||(c.modelGroup==='cultivate'&&c.modelRole?c.modelRole+'位':null),
   c.ruleLabel||(CANDIDATE_RULE_GROUP_LABELS[c.ruleGroup]?(CANDIDATE_RULE_GROUP_LABELS[c.ruleGroup]+(CANDIDATE_ROLE_LABELS[c.ruleRole]?'・'+CANDIDATE_ROLE_LABELS[c.ruleRole]:'')):null)
  ]
 }));
}
const missingSortValue=v=>v==null||(typeof v==='number'&&!Number.isFinite(v));
function compareCandidateEntries(a,b,{column,direction}){
 const x=a.values[column],y=b.values[column],tie=a.values[0]-b.values[0];
 if(missingSortValue(x)||missingSortValue(y))return Number(missingSortValue(x))-Number(missingSortValue(y))||tie;
 const cmp=typeof x==='number'&&typeof y==='number'?x-y:String(x).localeCompare(String(y),'ja',{numeric:true});
 return direction*cmp||tie;
}
function nextSortDirection(column,sort=candidateSort){
 return sort.column===column?-sort.direction:COLUMN_METRICS[column]?-1:1;
}
function candidateCell(c,value,column,index){
 if(column===0)return index+1;
 if(column===5){
  const label=node('span',value??'―'),color=(c.ruleLabel?ALLOCATION_GROUPS:RENEWAL_GROUPS).find(([key])=>key===(c.modelGroup||c.category))?.[2]||RESEARCH_CATEGORY_COLORS[c.modelGroup||c.category];
  if(color)label.style.color=color;
  return {content:label};
 }
 return COLUMN_METRICS[column]?scoreText(value):value??'―';
}
function renderCandidateHeaders(){
 const {column,direction}=candidateSort;
 for(const button of document.querySelectorAll('.lab-candidate-sort')){
  const target=Number(button.dataset.sortColumn),active=target===column,th=button.parentElement;
  if(active)th.setAttribute('aria-sort',direction===1?'ascending':'descending');
  else th.removeAttribute('aria-sort');
  button.setAttribute('aria-label',button.textContent+'。クリックで'+(nextSortDirection(target)===-1?'降順':'昇順')+'に並べ替え');
 }
}
function renderCandidates(d=data){
 const body=$('lab-candidates'),champion=d?.comparison?.champion;
 const entries=candidateEntries(d).sort((a,b)=>compareCandidateEntries(a,b,candidateSort));
 body.replaceChildren();
 if(!entries.length)empty(body,8,'理論の全期間検証を待っています');
 else entries.slice(0,showAll?entries.length:3).forEach(({c,values},index)=>{
  const selected=champion&&(champion.id!=null?c.id===champion.id:champion.theoryNumber!=null&&c.theoryNumber===champion.theoryNumber);
  row(body,values.map((value,column)=>candidateCell(c,value,column,index)),selected?'lab-candidate-selected':null);
 });
 renderCandidateHeaders();
 const more=$('lab-more');
 more.hidden=entries.length<=3;
 setToggleLabel(more,showAll?'全理論表示':'上位理論表示');
}
function categoryGroups(d,metric='research'){
 const comparison=d.comparison||{};
 const candidates=(comparison.candidates||[]).map(c=>({...c,score:candidateMetric(c,d,metric)}));
 return groupsFor(d).map(([key,label,color])=>{
  const items=candidates.filter(c=>c.category===key);
  const plotted=items.filter(c=>Number.isFinite(c.score)).sort((a,b)=>a.score-b.score);
  const len=plotted.length,mid=Math.floor(len/2);
  const median=len?(len%2?plotted[mid].score:(plotted[mid-1].score+plotted[mid].score)/2):null;
  return {key,label,color,plotted,median};
 });
}
// Shared chart primitives. Each chart retains its own coordinate system.
const SVG_NS='http://www.w3.org/2000/svg';
function svgChart(width,height,label){
 const svg=document.createElementNS(SVG_NS,'svg');
 svg.setAttribute('viewBox','0 0 '+width+' '+height);
 svg.setAttribute('role','img');
 svg.setAttribute('aria-label',label);
 const add=(tag,attrs,t,parent=svg)=>{
  const e=document.createElementNS(SVG_NS,tag);
  for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);
  if(t!=null)e.textContent=t;
  parent.append(e);return e;
 };
 return {svg,add};
}
const CHART_REFERENCE_STYLE={stroke:'#c62828','stroke-width':2};
function distributionScale(values){
 const finite=values.filter(Number.isFinite);
 if(!finite.length)return null;
 // Keep the standard evaluation range even when all theories cluster.
 const min=Math.min(50,Math.floor(Math.min(...finite)/10)*10);
 const max=Math.max(110,Math.ceil(Math.max(...finite)/10)*10);
 const ticks=Array.from({length:(max-min)/10+1},(_,i)=>min+i*10);
 return {min,max,ticks};
}
// Switching either evaluation control updates the three synchronized views.
function selectEvaluation(d,metric,direction=-1){
 if(!d)return;
 distributionMetric=metric;
 candidateSort={column:EVALUATIONS[metric].column,direction};
 renderCandidates(d);
 renderCategoryDistribution(d,categoryGroups(d,metric),metric);
 renderYearlyComparison(d);
}
function renderCategoryDistribution(d,groups=categoryGroups(d,distributionMetric),metric=distributionMetric){
 const adoption=metric!=='research',{label,next}=EVALUATIONS[metric];
 const host=$('lab-category-distribution');if(!host)return;host.replaceChildren();
 const toggleLabel=()=>{
  const button=node('button','値は'+label,'lab-distribution-toggle');button.type='button';
  button.setAttribute('aria-label','値は'+label+'。クリックで'+EVALUATIONS[next].label+'に切替');
  button.addEventListener('click',()=>{
   selectEvaluation(d,next);
   host.querySelector('.lab-distribution-toggle')?.focus({preventScroll:true});
  });return button;
 };
 const values=groups.flatMap(g=>g.plotted.map(c=>c.score));
 if(!values.length){host.append(node('p',label+'の集計待ち','lab-note'));const legend=node('div',null,'lab-chart-legend');legend.append(toggleLabel());host.append(legend);return;}
 const comparison=d.comparison||{},years=(comparison.researchYears?.length?comparison.researchYears:Object.keys(comparison.baseline||{}).filter(y=>isResearchYear(y,d))).map(String);
 // The validation reference is the exact incumbent score used by this round's gate,
 // never the new champion's score after promotion or a different snapshot.
 const gate=d.shadow?.id===comparison.champion?.id?d.shadow?.historical:null;
 const adopted=adoption?(metric==='overall'?gate?.incumbentScore:gate?.incumbentCheckScore):periodScore(years,comparison.adopted?.yearly);
 const selectedId=comparison.champion?.id;
 if(Number.isFinite(adopted))values.push(adopted);
 // Fit every score and the adopted reference within exact ten-point ticks.
 const {min,max,ticks}=distributionScale(values);
 const width=Math.max(300,Math.round(host.clientWidth||640)),labelFont=width<450?11:12;
 // Measure the rendered SVG glyphs, including the actual fallback font and weight.
 const {svg,add}=svgChart(width,180,groups.length+'研究区分の'+label+'分布。点は各理論、区分色の実線は区分中央値、赤い太実線は採用理論、金色の輪は選出理論。');
 host.append(svg);
 const labelAttrs={'text-anchor':'end',fill:'var(--ink)','font-size':labelFont};
 const labelWidth=Math.max(0,...groups.map(g=>{
  const probe=add('text',{x:0,y:0,...labelAttrs},g.label);
  const extent=-probe.getBBox().x;
  probe.remove();
  return extent;
 }));
 const left=Math.ceil(labelWidth)+12,right=width-16;
 const categorySize=d.periods?.categorySize||24;
 const denseTicks=(right-left)/(ticks.length-1)<26;
 const top=8,step=1,slots=groups.map(g=>g.plotted.length||d.periods?.categoryCounts?.[g.key]||categorySize),axisY=top+slots.reduce((a,b)=>a+b,0)*step+6,height=axisY+(denseTicks?37:19);
 svg.setAttribute('viewBox','0 0 '+width+' '+height);
 const x=v=>left+(v-min)/(max-min)*(right-left);
 for(const v of ticks){
  add('line',{x1:x(v),x2:x(v),y1:top-4,y2:axisY,stroke:'var(--line)'});
  const tickX=x(v),tickY=axisY+12;
  add('text',{x:tickX,y:denseTicks?tickY:axisY+15,'text-anchor':denseTicks?'end':'middle',fill:'var(--muted)','font-size':10,...(denseTicks?{transform:'rotate(-90 '+tickX+' '+tickY+')'}:{})},v);
 }
 if(Number.isFinite(adopted)){
  add('line',{x1:x(adopted),x2:x(adopted),y1:top-4,y2:axisY,...CHART_REFERENCE_STYLE,'data-adopted-reference':'true'});
 }
 groups.forEach((g,i)=>{
  const start=top+slots.slice(0,i).reduce((a,b)=>a+b,0)*step;
  const cy=start+slots[i]*step/2;
  add('text',{x:left-8,y:cy+4,...labelAttrs},g.label);
  if(!g.plotted.length)return;
  add('line',{x1:x(g.plotted[0].score),x2:x(g.plotted.at(-1).score),y1:cy,y2:cy,stroke:g.color,'stroke-opacity':.35,'stroke-width':2});
  // All populated categories share a continuous, uniformly spaced vertical grid.
  // Place theories in ascending theory-number order, independently of their scores.
  const ordered=[...g.plotted].sort((a,b)=>String(a.theoryNumber||a.id||'').localeCompare(String(b.theoryNumber||b.id||''),'ja',{numeric:true}));
  const points=ordered.map((c,j)=>({c,cx:x(c.score),cy:start+(j+.5)*step}));
  add('line',{x1:x(g.median),x2:x(g.median),y1:cy-12,y2:cy+12,stroke:g.color,'stroke-width':2.3});
  for(const p of points){
   add('circle',{cx:p.cx,cy:p.cy,r:3,fill:g.color,'fill-opacity':.85});
  }
  for(const p of points.filter(p=>p.c.id===selectedId)){
   add('circle',{cx:p.cx,cy:p.cy,r:5.7,fill:'none',stroke:'#b27b20','stroke-width':2});
  }
 });
 const legend=node('div',null,'lab-chart-legend');
 legend.append(toggleLabel());
 for(const [symbol,label,cls] of [['●','研究理論','lab-dist-dot'],['◎','選出理論','lab-dist-selected'],['┃','区分中央値','lab-dist-median'],['┃','採用理論','lab-dist-adopted']]){
  if(label==='採用理論'&&!Number.isFinite(adopted))continue;
  const item=node('span');item.append(node('span',symbol,cls),document.createTextNode(' '+label));legend.append(item);
 }
 host.append(legend);
}
function renderCategoryResults(d){
 const groups=categoryGroups(d,distributionMetric),keys=new Set(groups.map(g=>g.key));
 const unclassified=(d.comparison?.candidates||[]).filter(c=>!keys.has(c.category)).length;
 const note=$('lab-category-note');note.hidden=!unclassified;note.textContent=unclassified?'区分記録なし：'+fmt(unclassified)+'理論（集計対象外）。':'';
 renderCategoryDistribution(d,groups,distributionMetric);
}
function chart(history){
 const host=$('lab-chart');host.replaceChildren();
 if(!history.length){host.append(node('p','継続研究のラウンド1集計後に表示します。','lab-note'));return;}
 const width=Math.max(280,Math.round(host.clientWidth||640)),left=42,right=width-22;
 const {svg,add}=svgChart(width,174,'研究評価・判定評価・総合評価の推移。細い縦実線は研究方針変更、赤い太い縦実線は新理論採用決定。');
 const validationScore=h=>historicalValidationScore(h.champion,data);
 const scoreColor=CHART_COLORS.teal,checkColor=CHART_COLORS.blue,totalColor=CHART_COLORS.purple;
 const series=[['研究評価',scoreColor,h=>h.champion?.score],['判定評価',checkColor,validationScore],['総合評価',totalColor,h=>h.champion?.totalScore]];
 const values=history.flatMap(h=>series.map(([, ,get])=>get(h))).filter(Number.isFinite);
 const min=50,max=110;
 const x=i=>left+(history.length===1?(right-left)/2:i*(right-left)/(history.length-1)),y=v=>153-(v-min)/(max-min)*145;
 const gridStyle={stroke:'#dce3df','stroke-width':1};
 for(let i=0;i<=6;i++){const v=max-i*10;add('line',{x1:left,y1:y(v),x2:right,y2:y(v),...gridStyle});add('text',{x:left-5,y:y(v)+4,'text-anchor':'end',fill:'#65716a','font-size':10},Number(v.toFixed(2)).toString());}
 const policyRounds=new Set([...document.querySelectorAll('#lab-policy-history [data-policy-round]')].map(el=>Number(el.dataset.policyRound)));
 if(Number.isInteger(data?.renewal?.singleLineageStart))policyRounds.add(data.renewal.singleLineageStart);
 if(Number.isInteger(data?.renewal?.allocationStart))policyRounds.add(data.renewal.allocationStart);
 if(Number.isInteger(data?.renewal?.parentReselectionStart))policyRounds.add(data.renewal.parentReselectionStart);
 const firstV2=data?.renewal?.ruleModeFirstCompleted;
 if(Number.isInteger(firstV2))policyRounds.add(firstV2);
 history.forEach((h,i)=>{
  if(policyRounds.has(h.round))add('line',{x1:x(i),x2:x(i),y1:y(max),y2:y(min),...gridStyle,'data-policy-round':h.round});
 });
 const defs=add('defs',{}),clip=document.createElementNS(SVG_NS,'clipPath'),rect=document.createElementNS(SVG_NS,'rect');
 clip.setAttribute('id','lab-score-clip');rect.setAttribute('x',left-8);rect.setAttribute('y',8);rect.setAttribute('width',right-left+16);rect.setAttribute('height',145);clip.append(rect);defs.append(clip);
 for(const [,color,get] of series){
  let points=[];
  const flush=()=>{if(points.length>1)add('polyline',{points:points.join(' '),fill:'none',stroke:color,'stroke-width':2,'stroke-linejoin':'round','clip-path':'url(#lab-score-clip)'});points=[];};
  history.forEach((h,i)=>{const v=get(h);if(Number.isFinite(v))points.push(x(i)+','+y(v));else flush();});flush();
 }
 const events=data?.production?.events||[];
 history.forEach((h,i)=>{
  if(!events.some(e=>e.event==='promote'&&Number(e.reason?.round)===Number(h.round)&&e.id===h.champion?.id))return;
  add('line',{x1:x(i),x2:x(i),y1:y(max),y2:y(min),...CHART_REFERENCE_STYLE,'data-adoption-round':h.round});
 });
 const stride=Math.max(1,Math.ceil(history.length/Math.max(4,Math.floor((right-left)/55))));
 history.forEach((h,i)=>{if(i%stride===0||i===history.length-1)add('text',{x:x(i),y:170,'text-anchor':'middle',fill:'#65716a','font-size':10},h.round);});
 host.append(svg);const legend=node('div',null,'lab-chart-legend');for(const [label,color] of series){const item=node('span','━ '+label);item.style.color=color;legend.append(item);}const adopted=node('span');adopted.append(node('span','┃','lab-dist-adopted'),document.createTextNode(' 採用理論'));legend.append(adopted);host.append(legend);
 if(values.some(v=>v<min||v>max))host.append(node('p','50～110の範囲外の評価値は履歴表で確認できます。','lab-note'));
}
function selectionStatus(d){
 const champion=d.comparison?.champion;
 const s=d.shadow;
 const matching=s&&champion&&((s.id!=null&&s.id===champion.id)||(s.id==null&&s.theoryNumber!=null&&s.theoryNumber===champion.theoryNumber));
 const saved=d.history?.findLast(h=>h.champion?.id===champion?.id&&h.champion?.theoryNumber===champion?.theoryNumber);
 const status=matching?s.status:saved?.adoptionStatus;
 return {promoted:'採用',adopted:'採用',not_qualified:'不採用',implementation_pending:'不採用（本番適用準備中）',pending:'判定保留',comparison_pending:'判定保留（採用理論の再評価待ち）',previously_adopted:'不採用（再採用対象外）'}[status]||'判定待ち';
}

function renderRawRacing(d){
 const host=$('lab-raw-racing');
 const coverage=d.rawRacing?.coverage;
 const prior=d.periods?.priorHistory||{};
 const rate=(n,total)=>Number.isFinite(n)&&Number.isFinite(total)&&total>0&&n>=0&&n<=total?pct(100*n/total):'―';
 const lines=[node('div','更新日時：'+dt(d.publishedAt||coverage?.updatedAt))];
 const years=Object.entries(coverage?.years||{}).sort((a,b)=>Number(a[0])-Number(b[0]));
 for(const [year,v] of years)lines.push(node('div',year+'年：'+rate(v.complete,v.expected)));
 lines.push(node('div','過去走競走馬情報：'+rate(prior.checked,prior.horses)));
 lines.push(node('div','過去走競走結果：'+rate(prior.acquiredRaces,prior.expectedRaces)));
 host.replaceChildren(...lines);
}

function renderParentPools(d){
 const body=$('lab-parent-pools');body.replaceChildren();
 const parents=d.renewal?.parents||{},rules=d.renewal?.parentRules||{};
 const single=Number.isInteger(d.renewal?.singleLineageStart)||Number(d.round)>=281;
 const heats=single?['A']:['A','B','C'];
 for(const [i,heat] of heats.entries()){
  const pools=[
   ['継承モデル',['score','stability','expansion'].map(role=>parents[role]?.[i])],
   ...(single?[['育成モデル',d.renewal?.cultivationParents||[]]]:[]),
   ['継承ルール',['score','stability','expansion'].map(role=>rules[heat]?.[role])]
  ];
  for(const [kind,entries] of pools){
   const title=single?kind:kind+' '+heat;
   const cells=[{t:title,c:'lab-parent-category'}];
   for(let slot=0;slot<3;slot++){
    const e=entries[slot],label=e?.theoryNumber||e?.label||'―';
    const number=node('strong',label);
    if(e?.changed&&label!=='―')number.classList.add('lab-parent-changed');
    cells.push({content:number},scoreText(e?.researchScore),scoreText(e?.checkScore));
   }
   row(body,cells);
  }
 }
}
// Retain the former heat modes for legacy snapshots.
const HISTORY_MODES=['latest','all','A','B','C'];
function historicalValidationScore(theory,d){
 return periodScore(Object.keys(theory?.yearly||{}).filter(y=>isValidationYear(y,d)),theory?.yearly);
}
function historyModes(){return Number.isInteger(data?.renewal?.singleLineageStart)?HISTORY_MODES.slice(0,2):HISTORY_MODES;}
function historyHeat(round){return Number.isInteger(round)&&round>=201?['A','B','C'][(round-201)%3]:null;}
function historySelection(history=data?.history||[],mode=historyModes()[historyMode]||'latest'){
 const hist=[...history].sort((a,b)=>b.round-a.round);
 return ['A','B','C'].includes(mode)?hist.filter(h=>historyHeat(h.round)===mode):hist;
}
function renderHistoryChart(){chart(historySelection().reverse());}
function renderHistory(){
 const hb=$('lab-history');hb.replaceChildren();
 const mode=historyModes()[historyMode]||'latest',hist=historySelection(),more=$('lab-history-more');
 const shown=mode==='latest'?hist.slice(0,3):hist;
 if(!shown.length)empty(hb,10,['A','B','C'].includes(mode)?'対象ヒートの集計待ち':'継続研究の集計待ち');
 else shown.forEach(h=>{
  const adopted=['promoted','adopted'].includes(h.adoptionStatus);
  const decision=adopted?'採用':['not_qualified','implementation_pending','previously_adopted'].includes(h.adoptionStatus)?'不採用':['pending','comparison_pending'].includes(h.adoptionStatus)?'保留':'未判定';
  const champion=h.champion,check=historicalValidationScore(champion,data);
  row(hb,[champion?.theoryNumber||'―',decision,scoreText(champion?.score),scoreText(check),scoreText(champion?.totalScore),...ALLOCATION_GROUPS.map(([key])=>h.round>=201?scoreText(h.categoryCheckMedians?.[key]):'―'),Number.isFinite(h.durationSeconds)&&h.durationSeconds>0?clockText(h.durationSeconds):'―'],adopted?'lab-history-adopted':null);
 });
 more.hidden=!(data?.history||[]).length;
 setToggleLabel(more,mode==='latest'?'直近ラウンド表示':mode==='all'?'全ラウンド表示':'ヒート'+mode+'表示');
 renderHistoryChart();
}
// Public Actions status is independent of the last published research checkpoint.
let actionsStatus=null,actionsCheckedAt=0,actionsCheckBusy=false;
const actionsURL='https://api.github.com/repos/nobusukeyanagi/predictjra/actions/workflows/renewal-operational.yml';
function researchAlive(d){
 // A deliberate round-boundary hold takes precedence over CI activity.
 if(d?.state==='paused'||d?.maintenance?.paused===true)return false;
 if(actionsStatus!==null)return actionsStatus;
 const age=Date.now()-Date.parse(d?.checkpointAt||'');
 return Number.isFinite(age)&&age<10*60000;
}
// Production replay is independent of the current research round.
function productionProgress(d){
 const latest=(d.production?.events||[]).at(-1);
 if(latest?.event!=='promote')return {label:'―',state:'pending',title:'予想公開'};
 const same=latest.eventId===d.production?.replay?.eventId;
 const round=Number(latest.reason?.round);
 const title='予想公開'+(Number.isFinite(round)?'（ラウンド '+round+'）':'');
 if(!same)return {label:'公開準備中',state:'active',title};
 if(round===Number(d.round))return {label:'完了',state:'done',title};
 return {label:'―',state:'pending',title:'予想公開'};
}
// The continuous fill is a time estimate, with checkpoint-based fallback.
let roundClock={round:null,startedAt:null,elapsed:0};
function roundTimeFraction(elapsed,average,complete=false){
 return complete?1:Math.min(.99,Math.max(0,elapsed/average));
}
function clockText(seconds){
 const s=Math.max(0,Math.floor(seconds)),m=Math.floor(s/60);
 return m+':'+String(s%60).padStart(2,'0');
}
function paintRoundTime(d,now=Date.now()){
 const track=$('lab-rounds'),note=$('lab-round-time'),timing=d?.roundTiming;
 if(!track||!note)return;
 const average=timing?.averageSeconds,estimated=timing?.basis==='fixed'||timing?.basis==='fallback';
 const enabled=timing?.round===d?.round&&(estimated||timing.sampleCount===10)&&Number.isFinite(average)&&average>0;
 const clockStart=timing?.displayStartedAt||timing?.startedAt;
 const animate=enabled&&track.classList.contains('lab-time-progress')&&roundClock.round===d.round&&roundClock.startedAt===clockStart;
 track.classList.toggle('lab-time-animate',animate);
 // Cancel any in-flight registered-property transition before replacing the round.
 if(!animate){track.style.transition='none';void getComputedStyle(track).getPropertyValue('--round-progress');}
 track.classList.toggle('lab-time-progress',enabled);
 note.hidden=!enabled;
 if(!enabled){
  const fraction=checkpointFraction(d);
  track.style.setProperty('--round-progress',(fraction*100).toFixed(4)+'%');
  track.setAttribute('aria-valuenow',String(Math.round(fraction*100)));
  track.setAttribute('aria-valuetext','検証進捗 '+Math.round(fraction*100)+'%');
  track.removeAttribute('aria-description');
  void getComputedStyle(track).getPropertyValue('--round-progress');track.style.removeProperty('transition');return;
 }
 const start=Date.parse(clockStart||''),valid=Number.isFinite(start);
 if(roundClock.round!==d.round||roundClock.startedAt!==clockStart){
  roundClock={round:d.round,startedAt:clockStart,elapsed:0};
  const checkpoint=Date.parse(d.checkpointAt||'');
  if(valid&&Number.isFinite(checkpoint))roundClock.elapsed=Math.max(0,(Math.min(checkpoint,now)-start)/1000);
 }
 const complete=Boolean(d.rounds?.find(r=>r.round===d.round)?.adoptionComplete);
 const stopped=Date.parse(timing.displayStoppedAt||'');
 if(valid&&Number.isFinite(stopped))roundClock.elapsed=Math.max(0,(Math.min(stopped,now)-start)/1000);
 else if(valid&&researchAlive(d)&&!complete)roundClock.elapsed=Math.max(0,(now-start)/1000);
 const fraction=roundTimeFraction(roundClock.elapsed,average,complete);
 track.style.setProperty('--round-progress',(fraction*100).toFixed(4)+'%');
 if(!animate){void getComputedStyle(track).getPropertyValue('--round-progress');track.style.removeProperty('transition');}
 note.textContent='経過時間 '+clockText(roundClock.elapsed);
 track.setAttribute('aria-valuenow',String(Math.floor(fraction*100)));
 track.setAttribute('aria-valuetext','時間による進捗目安 '+Math.floor(fraction*100)+'%');
 track.setAttribute('aria-description','各工程の完了状態とは独立した推定値。');
}
function paintResearchState(d){
 const alive=researchAlive(d),tile=$('lab-kpis')?.firstElementChild;
 if(tile){
  tile.querySelector('strong').textContent=alive?'研究中':'停止中';
 }
 const status=$('lab-status');
 if(status){
  const active=productionProgress(d).state==='active';
  status.textContent=(active?'予想公開作業中・':'')+'最終更新 '+dt(d.checkpointAt);
 }
 paintRoundTime(d);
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
// Each section depends only on its own data; progress checkpoints need not
// rebuild unchanged comparison tables, historical charts, or long histories.
const sectionKeys=new Map();
function updateSection(name,value,draw){
 const key=JSON.stringify(value);
 if(sectionKeys.has(name)&&sectionKeys.get(name)===key)return;
 draw();
 sectionKeys.set(name,key);
}
function checkpointFraction(d){
 const r=d.rounds?.find(x=>x.round===d.round);
 if(!r)return 0;
 if(r.adoptionComplete)return 1;
 const years=[...new Set((d.years?.length?d.years:[2022,2023,2024,2025,2026]).map(Number))];
 const finishedYears=new Set((r.years||[]).map(y=>Number(y.year)));
 const defaultSize=d.periods?.categorySize||24;
 let sum=1; // Generation, four research categories, adoption: six equally weighted stages.
 const groups=r.groupProgress&&'cultivate' in r.groupProgress?ALLOCATION_GROUPS.filter(([key])=>r.groupProgress[key]?.length):r.groupProgress&&RENEWAL_GROUPS.some(([key])=>key in r.groupProgress)?RENEWAL_GROUPS:RESEARCH_GROUPS;
 groups.forEach(([key],group)=>{
  const categorySize=d.periods?.categoryCounts?.[key]||defaultSize;
  const checkpoints=r.groupProgress?.[key]||[];
  const total=checkpoints.length?checkpoints.reduce((n,x)=>n+Number(x.total||0),0):categorySize*years.length;
  const completed=checkpoints.length?checkpoints.reduce((n,x)=>n+Number(x.done||0),0):
   key.startsWith('selection')?categorySize*finishedYears.size:
   Math.min(categorySize,Math.max(0,(r.expandedDone||0)-(group%2)*(d.periods?.categoryCounts?.['index-evolve']||defaultSize)))*years.length;
  sum+=r.complete?1:total?Math.max(0,Math.min(1,completed/total)):0;
 });
 return Math.min(.99,sum/(groups.length+2));
}
function renderProgress(d){
 const progressStatus=researchAlive(d)?'研究中':'停止中';
 replace('lab-kpis',kpi('状態',progressStatus),kpi('当回ラウンド',fmt(d.round)),kpi('累計研究理論数',fmt(d.candidateEvaluations)),kpi('採用研究理論数',fmt(new Set((d.production?.events||[]).filter(e=>e.event==='promote').map(e=>e.id)).size)));
 paintResearchState(d);
}
let oldModelOriginality,oldResearchProgram;
function renderPolicy(d){
 oldModelOriginality??=$('lab-policy-model-originality').textContent;
 oldResearchProgram??=$('lab-policy-research-program').textContent;
 const v2=d.renewal?.ruleMode==='shared-v2',start=d.renewal?.ruleModeFirstCompleted,single=Number.isInteger(d.renewal?.singleLineageStart);
 for(const el of document.querySelectorAll('[data-single-text]')){
  el.dataset.legacyText??=el.textContent;
  el.textContent=single?el.dataset.singleText:el.dataset.legacyText;
 }
 $('lab-policy-rules-v1').hidden=v2;
 $('lab-policy-rules-v2').hidden=!v2;
 $('lab-policy-parent-rules-v2').hidden=!v2;
 $('lab-policy-parent-update').textContent=v2?(single?'親モデル・親ルールを更新':'当回ヒートの親モデル・親ルールを更新'):'当回ヒートの親モデルを更新';
 const detail=$('lab-policy-parent-update-detail');
 detail.replaceChildren(document.createTextNode('高評価・安定性・独自性の3枠'),node('br'),document.createTextNode(v2?'モデル・ルールを独立して選定':'共通ルールの有効性を検証'));
 $('lab-policy-model-originality').textContent=v2?'モデル構造差20%、予想差80%とする。モデル構造差は使用データ30%、評価方法30%、係数20%、学習範囲10%、学習設定10%とする。予想差は共通12ルールと研究期間の全レースを比較し、本命50%、対抗25%、相手の集合差25%とする。他の8親モデルとの最小の差を独自率（0～1）とし、研究評価×（1＋独自率）÷2を重視する。':oldModelOriginality;
 if(single)$('lab-policy-model-originality').textContent=$('lab-policy-model-originality').textContent.replace('他の8親モデル','他の2親モデル');
 $('lab-policy-research-program').textContent=v2?'9モデルと共通12ルールによる108理論を検証する。他ヒートの比較用6モデルも含めて並列処理し、学習・検証結果を再利用する。親モデル・親ルールの更新と採用判定を行い、確定保存後は01・03の必要な処理と次回研究を独立して進める。定時起動は停止時の復旧用とする。':oldResearchProgram;
 if(single)$('lab-policy-research-program').textContent=$('lab-policy-research-program').textContent.replace('他ヒートの比較用6モデルも含めて並列処理し','9モデルを並列処理し');
 $('lab-policy-history-v2').hidden=!Number.isInteger(start);
 $('lab-policy-history-v2-title').textContent=Number.isInteger(start)?'L'+start+'　共通12ルール・親ルール制へ移行':'';
 const allocation=d.renewal?.allocationStart;
 const change=$('lab-policy-history-allocation');change.hidden=!Number.isInteger(allocation);
 if(Number.isInteger(allocation)){change.dataset.policyRound=allocation;$('lab-policy-history-allocation-title').textContent='L'+allocation+'　育成区分・ルール配分・理論番号の変更';}
 const reselection=d.renewal?.parentReselectionStart,reselect=Number.isInteger(reselection);
 const reselectionHistory=$('lab-policy-history-reselection');
 reselectionHistory.hidden=!reselect;
 if(reselect){
  reselectionHistory.dataset.policyRound=reselection;
  $('lab-policy-history-reselection-title').textContent='L'+reselection+'　継承モデルの再選定';
  $('lab-policy-parent-selection').textContent='前回の9モデルから、高評価・安定性・独自性の順に重複なく3モデルを選定する。高評価は9モデル、安定性は残り8モデル、独自性は残り7モデルを対象とし、既存の役割に制約されない。各モデルは共通12ルールのうち研究評価が最高の理論を代表とし、判定評価は選定に用いない。継承対象から外れた親モデルは探索材料として保存する。';
  $('lab-policy-model-originality').textContent=$('lab-policy-model-originality').textContent.replace('他の2親モデル','先に選定した高評価・安定性モデル');
 }
 const activeYears=d.renewal?.researchYears||[2020,2021,2022,2023,2024];
 const policy=$('lab-policy-research-years');if(policy)policy.textContent='研究期間｜'+Math.min(...activeYears)+'～'+(validationStart(d)-1)+'年';
}
// Unified yearly comparison.
function yearlyValues(theory,subset,adopted,selected=false){
 const records=theory?.yearly;
 const win=overallROI(subset,records,'win'),tri=overallROI(subset,records,'tri');
 const score=Number.isFinite(win)&&Number.isFinite(tri)?(win+tri)/2:null;
 const cell=selected?{t:scoreText(score),c:comparisonClass(score,periodScore(subset,adopted?.yearly))}:scoreText(score);
 return [cell,pct(win),pct(tri)];
}
function renderYearlyComparison(d){
 const c=d.comparison,b=$('lab-yearly');b.replaceChildren();
 const periodNote=$('lab-comparison-period-note'),plannedResearch=(d.renewal?.researchYears||[2020,2021,2022,2023,2024]).map(String);
 const notes=[];
 if(c?.adopted&&!c.adopted.sameSnapshot)notes.push('採用理論は採用時の集計結果（再評価待ち）');
 periodNote.hidden=!notes.length;periodNote.textContent=notes.join(' ');
 const best=c?.[EVALUATIONS[distributionMetric].best]?.champion;
 $('lab-research-highest-label').textContent=theoryHeading('最高',best);
 $('lab-previous-label').textContent=theoryHeading('選出',c?.champion);
 $('lab-best-label').textContent=theoryHeading('採用',c?.adopted);
 $('lab-selected-heading').textContent=c?.champion?.theoryNumber?'採用判定 '+c.champion.theoryNumber+' '+selectionStatus(d):'採用判定（判定待ち）';
 const ys=Object.keys(c?.baseline||{}).sort((a,b)=>Number(a)-Number(b));
 const research=ys.filter(y=>isResearchYear(y,d)),validation=ys.filter(y=>isValidationYear(y,d));
 const displayResearch=[...new Set([...plannedResearch,...research])].sort((a,b)=>Number(a)-Number(b));
 const plannedValidation=(d.periods?.validationYears||c?.validationYears||[]).map(String);
 const displayValidation=[...new Set([...plannedValidation,...validation])].sort((a,b)=>Number(a)-Number(b));
 const periods=[...displayResearch.map(y=>[y,[y],false,!research.includes(y)]),['研究期間',research,true],...displayValidation.map(y=>[y,[y],false,!validation.includes(y)]),['判定期間',validation,true],['全期間',ys,false]];
 for(const [label,subset,official,placeholder] of periods){
  if(placeholder||!subset.length){row(b,[label,...Array(9).fill('―')],official?'lab-period-highlight':undefined);continue;}
  row(b,[label,...yearlyValues(c?.champion,subset,c?.adopted,true),...yearlyValues(c?.adopted,subset),...yearlyValues(best,subset)],official?'lab-period-highlight':undefined);
 }
}
function renderComparison(d){
 const c=d.comparison;
 $('lab-comparison-label').textContent=c?.label?(/^ラウンド\d+$/.test(c.label)?'研究結果 '+c.label:c.label):'研究結果（集計待ち）';
 renderYearlyComparison(d);
 renderCandidates(d);renderCategoryResults(d);
}
function render(d){
 data=d;$('lab-content').hidden=false;
 $('lab-load-status').hidden=true;
 $('lab-status').removeAttribute('aria-description');
 updateSection('progress',[d.round,d.rounds.find(x=>x.round===d.round),d.years,d.candidateEvaluations,d.production,d.state,d.maintenance],()=>renderProgress(d));
 paintResearchState(d);
 updateSection('policy',[d.periods,d.renewal],()=>renderPolicy(d));
 updateSection('comparison',[d.comparison,d.renewal?.researchYears,d.periods?.validationYears,d.shadow,d.history?.at(-1)?.adoptionStatus],()=>renderComparison(d));
 updateSection('history',[d.history,d.production?.events],()=>{
  renderHistory();
 });
 updateSection('parents',d.renewal,()=>renderParentPools(d));
 updateSection('raw',[d.rawRacing,d.periods?.priorHistory,d.publishedAt],()=>renderRawRacing(d));
 refreshActionsState();
}
let lastDashboardText=null;
async function refresh(){
 if(busy||document.hidden)return;
 busy=true;
 try{
  const r=await fetch('./data/logic-lab.json',{cache:'no-cache'});
  if(!r.ok)throw Error('HTTP '+r.status);
  const raw=await r.text();
  if(raw!==lastDashboardText){
   const d=JSON.parse(raw);
   if(d.version!==1)throw Error('schema');
   render(d);
   lastDashboardText=raw;
  }else{
   $('lab-status').removeAttribute('aria-description');
   if(data)paintResearchState(data);
  }
 }catch(e){
  if(!data){$('lab-load-status').hidden=false;$('lab-load-status').textContent='研究データを取得できませんでした。自動で再取得します。';}
  else $('lab-status').setAttribute('aria-description','最新データの取得に失敗しました。直前の取得内容を表示中です。');
 }finally{busy=false;refreshActionsState();}
}
$('back-to-top').addEventListener('click',()=>window.scrollTo({top:0,behavior:'smooth'}));
for(const button of document.querySelectorAll('.lab-candidate-sort'))button.addEventListener('click',()=>{
 const column=Number(button.dataset.sortColumn);
 const metric=COLUMN_METRICS[column];
 const direction=nextSortDirection(column);
 if(metric)selectEvaluation(data,metric,direction);
 else{candidateSort={column,direction};renderCandidates();}
});
$('lab-more').addEventListener('click',()=>{
 showAll=!showAll;
 renderCandidates();
});
$('lab-history-more').addEventListener('click',()=>{
 historyMode=(historyMode+1)%historyModes().length;
 renderHistory();
});
refresh();
setInterval(refresh,60000);
setInterval(()=>{if(data&&!document.hidden)paintRoundTime(data);},1000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden){if(data)paintRoundTime(data);refresh();}});

let chartResizeFrame=0,lastChartWidths='';
window.addEventListener('resize',()=>{
 if(chartResizeFrame)return;
 chartResizeFrame=requestAnimationFrame(()=>{
  chartResizeFrame=0;
  const widths=[$('lab-chart').clientWidth,$('lab-category-distribution').clientWidth].join(':');
  if(!data||widths===lastChartWidths)return;
  lastChartWidths=widths;
  renderHistoryChart();renderCategoryDistribution(data);
 });
},{passive:true});
