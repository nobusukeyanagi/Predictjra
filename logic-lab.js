'use strict';
const $=id=>document.getElementById(id);
const fmt=n=>n==null||!Number.isFinite(Number(n))?'―':Number(n).toLocaleString('ja-JP');
const pct=n=>n==null||!Number.isFinite(Number(n))?'―':Number(n).toFixed(2)+'%';
const scoreText=n=>Number.isFinite(n)?n.toFixed(2):'―';
const dt=x=>x?new Date(x).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).replace(', ',' '):'―';
const node=(tag,t,cls)=>{const e=document.createElement(tag);if(t!=null)e.textContent=t;if(cls)e.className=cls;return e;};
const replace=(id,...items)=>$(id).replaceChildren(...items);
function row(body,cells,rowClass){const tr=node('tr',null,rowClass);for(const v of cells){const td=node('td',typeof v==='object'?v.t:v,typeof v==='object'?v.c:null);if(v&&typeof v==='object'&&v.content)td.append(v.content);tr.append(td);}body.append(tr);}
function empty(body,n,msg){const tr=node('tr');const td=node('td',msg);td.colSpan=n;tr.append(td);body.append(tr);}
const compare=(a,b)=>({t:pct(a),c:a==null||b==null?'':a>b?'lab-up':a<b?'lab-down':''});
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
const CHART_COLORS={teal:'#218477',blue:'#3268B4',purple:'#975589',indigo:'#465CB5',magenta:'#A34E85',ochre:'#B58A24'};
const RESEARCH_GROUPS=[['selection-evolve','既存進化',CHART_COLORS.teal],['selection-explore','既存探索',CHART_COLORS.indigo],['index-evolve','拡張進化',CHART_COLORS.magenta],['index-explore','拡張探索',CHART_COLORS.ochre]];
const RENEWAL_GROUPS=[['maintain','継承',CHART_COLORS.teal],['improve','進化',CHART_COLORS.indigo],['explore','探索',CHART_COLORS.magenta]];
const RESEARCH_CATEGORY_LABELS=Object.fromEntries([...RESEARCH_GROUPS,...RENEWAL_GROUPS].map(([key,label])=>[key,label]));
const groupsFor=d=>d?.comparison?.candidates?.some(c=>RENEWAL_GROUPS.some(([key])=>key===c.category))?RENEWAL_GROUPS:RESEARCH_GROUPS;
function theoryDescription(c){
 const s=c?.spec||{};
 const category=RESEARCH_CATEGORY_LABELS[c?.category]||'';
 if(s.family==='renewal'){
  const model=s.model||{},rawRule=s.rule||{},rule=rawRule.kind==='shared-legacy-v2'?rawRule.legacy||{}:rawRule,base=theoryDescription({spec:model.spec||{}}),features=[];
  if(c.ruleGroup){const groups={maintain:'継承',improve:'進化',deepen:'深化',explore:'探索'};features.push('ルール '+(groups[c.ruleGroup]||c.ruleGroup));}
  if(rule.kind==='shared-v2'){
   const formulas={'expected-return':'期待回収率',probability:'確率',edge:'期待値'};
   const selections={joint:'組合せ優先','win-first':'本命優先','top3-first':'3着以内率優先'};
   features.push((formulas[rule.formula]||'共通評価')+'・'+(selections[rule.selection]||'選定'));
  }
  if(Number.isFinite(rule.winWeight)){features.push('単勝・三連単の期待回収率 '+Math.round(rule.winWeight*100)+':'+Math.round((1-rule.winWeight)*100));if(rule.winCap!=null||rule.triCap!=null)features.push('推定払戻上限あり');}
  else features.push(...theoryDescription({spec:rule.kind==='selection'?rule.spec:{...(model.spec||{}),policy:rule.policy}}).features);
  if(model.structure?.blend)features.push('複合モデル');
  return {category,source:base.source,features};
 }
 const sources={index:'既存指数',components:'指数構成要素',market:'市場情報',ensemble:'複合情報',independent:'独立モデル'};
 const expandedSources={raw:'競走データ',recalculated:'再算出指数',hybrid:'競走データ＋再算出指数',existing:'既存指数','index-blend':'既存指数＋再算出指数',full:'全情報融合'};
 const expanded=s.family==='expanded',source=expanded?(expandedSources[s.config?.source||'raw']||'拡張モデル'):(sources[s.family]||'モデル');
 const features=[];
 const number=v=>typeof v==='number'&&Number.isFinite(v);
 const marketLabel=(value,part)=>number(value)?part+(value>0?'市場評価考慮':value<0?'人気重視':'3着以内率重視'):null;
 if(expanded){
  const p=s.policy||{};
  if(number(p.edge))features.push(p.edge>0?'本命 勝率・期待値考慮':'本命 勝率重視');
  if(number(p.place))features.push(marketLabel(p.place,'対抗・相手 '));
  features.push('独立評価');
 }else{
  const modes={policy:'D3選定',prob:'勝率重視',win:'勝率重視',edge:'期待値重視',value:'期待値重視',balanced:'バランス重視',direct:'収益予測重視'};
  let main=modes[s.main]||'';
  if(s.grammar&&s.main==='formula'){
   const weights=[['勝率',s.winPower],['3着以内率',s.placePower],['期待値',s.edgePower],['収益予測',s.directPower]].filter(([,v])=>number(v)&&v>0).sort((a,b)=>b[1]-a[1]);
   main=weights.length?(weights.length>1&&weights[1][1]>=weights[0][1]*.75?weights.slice(0,2).map(x=>x[0]).join('・')+'重視':weights[0][0]+'重視'):'複合評価';
   if(number(s.edgePower)&&s.edgePower<0)main+='（期待値逆補正）';
  }
  if(main)features.push('本命 '+main);
  if(number(s.second)&&s.second===s.other)features.push(marketLabel(s.second,'対抗・相手 '));
  else{
   if(number(s.second))features.push(marketLabel(s.second,'対抗 '));
   if(number(s.other))features.push(marketLabel(s.other,'相手 '));
  }
  if(s.grammar)features.push(s.pairMode==='joint'?'組合せ評価':'独立評価');
  else if(['policy','prob','win','edge','value','balanced','direct'].includes(s.main))features.push('独立評価');
  const context={distance:'距離別補正',surface:'馬場別補正',field:'頭数別補正'}[s.context];if(context)features.push(context);
 }
 const delta=expanded?s.policy?.delta:s.delta;
 if(number(delta))features.push(delta===0?'標準頭数':Math.abs(delta)+'頭'+(delta>0?'追加':'削減'));
 if(s.danger)features.push('危険馬除外');
 return {category,source,features:features.filter(Boolean)};
}
function theoryCell(c){
 const {category,source,features}=theoryDescription(c);
 const div=node('span',null,'lab-theory-description');
 if(category)div.append(node('span',category),document.createTextNode(' ｜ '));
 div.append(document.createTextNode(source+' ｜ '));
 const details=node('details',null,'lab-theory-details');
 details.append(node('summary','詳細'));
 if(features.length)details.append(node('div',features.join('・'),'lab-theory-features'));
 const s=c.spec||{};
 const labels={model:'モデル',rule:'ルール',legacy:'互換ルール',formula:'評価式',selection:'選定方法',combination:'組合せ方法',jointBlend:'組合せ比重',spec:'設定',kind:'ルール種別',blend:'複合評価',weight:'比重',winWeight:'単勝評価比重',winCap:'単勝推定払戻上限',triCap:'三連単推定払戻上限',family:'モデル種別',main:'本命選定',winPower:'勝率係数',placePower:'3着以内率係数',edgePower:'期待値係数',directPower:'収益予測係数',minWinRatio:'本命候補の最低勝率比',jointPower:'組合せ確率係数',marketPower:'市場確率係数',second:'対抗市場補正',other:'相手市場補正',delta:'選定頭数増減',danger:'危険馬除外',context:'条件別補正',pairMode:'評価方式',config:'モデル設定',policy:'選馬設定',grammar:'評価式',source:'情報源',edge:'期待値補正',place:'3着以内率の市場補正',window:'学習データ上限',refit:'再学習間隔',leaves:'最大葉数',iterations:'学習反復数',regularization:'正則化',algorithm:'学習方式',structure:'評価構造',portfolioMix:'組合せ評価比重',featureMode:'特徴量構成',raceClassMode:'競走クラスの活用',index:'指数算出設定'};
 function addEntries(obj,depth=0){
  for(const [key,value] of Object.entries(obj)){
   const label=labels[key]||key;
   if(value&&typeof value==='object'&&!Array.isArray(value)){details.append(node('div','　'.repeat(depth)+label+'：'));addEntries(value,depth+1);}
   else details.append(node('div','　'.repeat(depth)+label+'：'+(Array.isArray(value)?value.join(' / '):typeof value==='boolean'?(value?'あり':'なし'):String(value))));
  }
 }
 addEntries(s);
 const host=node('div');host.append(div,details);return host;
}

let data=null,showAll=false,historyMode=0,busy=false,adoptionMetric='validation';
function kpi(label,value){const div=node('div',null,'lab-kpi');div.append(node('span',label),node('strong',value));return div;}
function renderCandidates(){const b=$('lab-candidates');b.replaceChildren();const list=data?.comparison?.candidates||[],years=Object.keys(data?.comparison?.baseline||{}).filter(y=>isResearchYear(y,data));if(!list.length)empty(b,6,'理論の全期間検証を待っています');else list.slice(0,showAll?list.length:3).forEach((c,i)=>row(b,[i+1,c.theoryNumber||'―',scoreText(c.score),pct(overallROI(years,c.yearly,'win')),pct(overallROI(years,c.yearly,'tri')),{content:theoryCell(c),c:'lab-left'}]));$('lab-more').hidden=list.length<=3;$('lab-more').textContent=showAll?'上位3理論表示':'全'+list.length+'理論表示';}
function categoryGroups(d,metric='research'){
 const comparison=d.comparison||{};
 const years=(comparison.validationYears||Object.keys(comparison.baseline||{}).filter(y=>isValidationYear(y,d))).map(String);
 const allYears=Object.keys(comparison.baseline||{});
 const candidates=(comparison.candidates||[]).map(c=>metric==='validation'?{...c,score:periodScore(years,c.yearly)}:metric==='overall'?{...c,score:Number.isFinite(c.totalScore)?c.totalScore:periodScore(allYears,c.yearly)}:c);
 return groupsFor(d).map(([key,label,color])=>{
  const items=candidates.filter(c=>c.category===key);
  const plotted=items.filter(c=>Number.isFinite(c.score)).sort((a,b)=>a.score-b.score);
  const len=plotted.length,mid=Math.floor(len/2);
  const median=len?(len%2?plotted[mid].score:(plotted[mid-1].score+plotted[mid].score)/2):null;
  return {key,label,color,items,plotted,median};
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
const CHART_REFERENCE_STYLE={stroke:'var(--muted)','stroke-width':1.5,'stroke-dasharray':'4 3'};
function distributionScale(values){
 const finite=values.filter(Number.isFinite);
 if(!finite.length)return null;
 // Keep the standard evaluation range even when all theories cluster.
 const min=Math.min(50,Math.floor(Math.min(...finite)/10)*10);
 const max=Math.max(110,Math.ceil(Math.max(...finite)/10)*10);
 const ticks=Array.from({length:(max-min)/10+1},(_,i)=>min+i*10);
 return {min,max,ticks};
}
function renderCategoryDistribution(d,groups=categoryGroups(d),metric='research'){
 const adoption=metric!=='research',label=metric==='overall'?'総合評価':adoption?'判定評価':'研究評価';
 const host=$(adoption?'lab-validation-distribution':'lab-category-distribution');if(!host)return;host.replaceChildren();
 const toggleLabel=()=>{
  if(!adoption)return node('span','値は'+label);
  const button=node('button','値は'+label,'lab-distribution-toggle');button.type='button';
  button.setAttribute('aria-label','値は'+label+'。クリックで'+(metric==='overall'?'判定評価':'総合評価')+'に切替');
  button.addEventListener('click',()=>{
   adoptionMetric=metric==='overall'?'validation':'overall';
   renderCategoryDistribution(d,categoryGroups(d,adoptionMetric),adoptionMetric);
   host.querySelector('.lab-distribution-toggle')?.focus({preventScroll:true});
  });return button;
 };
 const values=groups.flatMap(g=>g.plotted.map(c=>c.score));
 if(!values.length){host.append(node('p',label+'の集計待ち','lab-note'));if(adoption){const legend=node('div',null,'lab-chart-legend');legend.append(toggleLabel());host.append(legend);}return;}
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
 const {svg,add}=svgChart(width,180,groups.length+'研究区分の'+label+'分布。点は各理論、実線は区分中央値、破線は採用理論、金色の輪は選出理論。');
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
  add('line',{x1:x(adopted),x2:x(adopted),y1:top-4,y2:axisY,...CHART_REFERENCE_STYLE});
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
 for(const [symbol,label,cls] of [['●','研究理論','lab-dist-dot'],['◎','選出理論','lab-dist-selected'],['┃','区分中央値','lab-dist-median'],['┊','採用理論','lab-dist-adopted']]){
  if(label==='採用理論'&&!Number.isFinite(adopted))continue;
  const item=node('span');item.append(node('span',symbol,cls),document.createTextNode(' '+label));legend.append(item);
 }
 host.append(legend);
}
function renderCategoryResults(d){
 const groups=categoryGroups(d);
 const unclassified=(d.comparison?.candidates||[]).filter(c=>!groupsFor(d).some(([key])=>key===c.category)).length;
 const note=$('lab-category-note');note.hidden=!unclassified;note.textContent=unclassified?'区分記録なし：'+fmt(unclassified)+'理論（集計対象外）。':'';
 renderCategoryDistribution(d,groups);
}
function chart(history){
 const host=$('lab-chart');host.replaceChildren();
 if(!history.length){host.append(node('p','継続研究のラウンド1集計後に表示します。','lab-note'));return;}
 const width=Math.max(280,Math.round(host.clientWidth||640)),left=42,right=width-22;
 const {svg,add}=svgChart(width,174,'研究評価・判定評価・総合評価の推移。縦破線は新理論採用決定。');
 const validationScore=h=>periodScore(Object.keys(h.champion?.yearly||{}).filter(y=>isValidationYear(y,data)),h.champion?.yearly);
 const scoreColor=CHART_COLORS.teal,checkColor=CHART_COLORS.blue,totalColor=CHART_COLORS.purple;
 const series=[['研究評価',scoreColor,h=>h.champion?.score],['判定評価',checkColor,validationScore],['総合評価',totalColor,h=>h.champion?.totalScore]];
 const values=history.flatMap(h=>series.map(([, ,get])=>get(h))).filter(Number.isFinite);
 const min=50,max=110;
 const x=i=>left+(history.length===1?(right-left)/2:i*(right-left)/(history.length-1)),y=v=>153-(v-min)/(max-min)*145;
 for(let i=0;i<=6;i++){const v=max-i*10;add('line',{x1:left,y1:y(v),x2:right,y2:y(v),stroke:'#dce3df'});add('text',{x:left-5,y:y(v)+4,'text-anchor':'end',fill:'#65716a','font-size':10},Number(v.toFixed(2)).toString());}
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
  add('line',{x1:x(i),x2:x(i),y1:y(max),y2:y(min),...CHART_REFERENCE_STYLE});
 });
 const stride=Math.max(1,Math.ceil(history.length/Math.max(4,Math.floor((right-left)/55))));
 history.forEach((h,i)=>{if(i%stride===0||i===history.length-1)add('text',{x:x(i),y:170,'text-anchor':'middle',fill:'#65716a','font-size':10},h.round);});
 host.append(svg);const legend=node('div',null,'lab-chart-legend');for(const [label,color] of series){const item=node('span','━ '+label);item.style.color=color;legend.append(item);}const adopted=node('span','┊ 採用');adopted.style.color='var(--muted)';legend.append(adopted);host.append(legend);
 if(values.some(v=>v<min||v>max))host.append(node('p','50～110の範囲外の評価値は履歴表で確認できます。','lab-note'));
}
function adoptionTable(host,headers,rows,tableClass){
 const wrap=node('div',null,'lab-scroll'),table=node('table'),head=node('thead'),tr=node('tr'),body=node('tbody');
 if(tableClass)table.className=tableClass;
 if(tableClass==='lab-historical-table'){
  const cols=node('colgroup');headers.forEach(()=>cols.append(node('col')));table.append(cols);
 }
 headers.forEach(label=>tr.append(node('th',label)));head.append(tr);table.append(head,body);
 rows.forEach(cells=>row(body,cells));wrap.append(table);host.append(wrap);
}
function decision(v){return {t:v===true?'合格':v===false?'不合格':'未判定',c:v===true?'lab-up':v===false?'lab-down':''};}
function decisionScore(value,passed){return {t:scoreText(value),c:passed===true?'lab-up':passed===false?'lab-down':''};}
function renderAdoption(d){
 const s=d.shadow,hist=$('lab-adoption-historical');
 hist.replaceChildren();
 const status={promoted:'採用',adopted:'採用',not_qualified:'不採用',implementation_pending:'不採用（本番適用準備中）',pending:'判定保留',comparison_pending:'判定保留（採用理論の再評価待ち）',previously_adopted:'不採用（再採用対象外）'}[s?.status]||'判定待ち';
 hist.append(node('h2','判定結果：'+status));
 if(s?.id&&d.comparison?.champion?.id&&s.id!==d.comparison.champion.id)hist.append(node('p','判定対象は最新の選出理論とは異なります。','lab-note'));
 const chartHost=node('div',null,'lab-category-distribution');chartHost.id='lab-validation-distribution';hist.append(chartHost);
 renderCategoryDistribution(d,categoryGroups(d,adoptionMetric),adoptionMetric);
 const h=s?.historical||{},c=h.checks||{};
 adoptionTable(hist,['評価','判定','選出','採用','判定項目'],[
 ['研究評価',decision(c.researchImprovement),decisionScore(h.researchScore,c.researchImprovement),scoreText(h.incumbentResearchScore),'選出理論の研究評価が採用理論を上回る'],
 ['判定評価',decision(c.checkImprovement),decisionScore(h.checkScore,c.checkImprovement),scoreText(h.incumbentCheckScore),'選出理論の判定評価が採用理論を上回る']
 ],'lab-historical-table');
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
 const table=body.closest('table');table.classList.add('lab-parent-nine','lab-parent-renewal');
 const parents=d.renewal?.parents||{},rounds=d.renewal?.heatRounds||{};
 for(const [i,heat] of ['A','B','C'].entries()){
  const r=rounds[heat],active=r?.active===true;
  const title=node('div',null,'lab-heat-label');title.append(node('strong',heat),node('span',r?.round?'R'+r.round:'―','lab-parent-scores'));
  const cells=[{content:title,c:'lab-parent-category'}];
  for(const role of ['score','stability','expansion']){
   const e=parents[role]?.[i];
   cells.push({content:node('strong',e?.theoryNumber||'―')},scoreText(e?.researchScore),scoreText(e?.checkScore));
  }
  row(body,cells,active?'lab-heat-active':null);
 }
}
function renderParentRules(d){
 const section=$('lab-parent-rule-section'),body=$('lab-parent-rules');
 const ruleState=d.renewal?.parentRules;
 section.hidden=!ruleState;body.replaceChildren();
 if(!ruleState)return;
 for(const heat of ['A','B','C']){
  const r=d.renewal?.heatRounds?.[heat],h=ruleState[heat];
  const title=node('div',null,'lab-heat-label');title.append(node('strong',heat),node('span',r?.round?'R'+r.round:'―','lab-parent-scores'));
  const cells=[{content:title,c:'lab-parent-category'}];
  for(const role of ['score','stability','expansion']){
   const e=h?.[role],label=node('strong',e?.label||'―');
   if(e?.initial)label.title='移行時の初期親ルール（正式番号・判定評価は当該ヒートの研究完了後）';
   cells.push({content:label},scoreText(e?.researchScore),scoreText(e?.checkScore));
  }
  row(body,cells,r?.active===true?'lab-heat-active':null);
 }
}
const HISTORY_MODES=['latest','all','A','B','C'];
function historyHeat(round){return Number.isInteger(round)&&round>=201?['A','B','C'][(round-201)%3]:null;}
function historySelection(history=data?.history||[],mode=HISTORY_MODES[historyMode]){
 const hist=[...history].sort((a,b)=>b.round-a.round);
 return ['A','B','C'].includes(mode)?hist.filter(h=>historyHeat(h.round)===mode):hist;
}
function renderHistoryChart(){chart(historySelection().reverse());}
function renderHistory(){
 const hb=$('lab-history');hb.replaceChildren();
 const mode=HISTORY_MODES[historyMode],hist=historySelection(),more=$('lab-history-more');
 const shown=mode==='latest'?hist.slice(0,3):hist;
 if(!shown.length)empty(hb,9,['A','B','C'].includes(mode)?'対象ヒートの集計待ち':'継続研究の集計待ち');
 else shown.forEach(h=>{
  const adopted=['promoted','adopted'].includes(h.adoptionStatus);
  const decision=adopted?'採用':['not_qualified','implementation_pending','previously_adopted'].includes(h.adoptionStatus)?'不採用':['pending','comparison_pending'].includes(h.adoptionStatus)?'保留':'未判定';
  const champion=h.champion,check=periodScore(Object.keys(champion?.yearly||{}).filter(y=>isValidationYear(y,data)),champion?.yearly);
  row(hb,[champion?.theoryNumber||'―',decision,scoreText(champion?.score),scoreText(check),scoreText(champion?.totalScore),...RENEWAL_GROUPS.map(([key])=>h.round>=201?scoreText(h.categoryCheckMedians?.[key]):'―'),Number.isFinite(h.durationSeconds)&&h.durationSeconds>0?clockText(h.durationSeconds):'―'],adopted?'lab-history-adopted':null);
 });
 more.hidden=!(data?.history||[]).length;
 more.textContent=mode==='latest'?'最新3ラウンド表示':mode==='all'?'全'+hist.length+'ラウンド表示':'ヒート'+mode+hist.length+'ラウンド表示';
 more.setAttribute('aria-label',more.textContent+'。クリックで表示を切替');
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
 const animate=enabled&&track.classList.contains('lab-time-progress')&&roundClock.round===d.round&&roundClock.startedAt===timing.startedAt;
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
 const start=Date.parse(timing.startedAt||''),valid=Number.isFinite(start);
 if(roundClock.round!==d.round||roundClock.startedAt!==timing.startedAt){
  roundClock={round:d.round,startedAt:timing.startedAt,elapsed:0};
  const checkpoint=Date.parse(d.checkpointAt||'');
  if(valid&&Number.isFinite(checkpoint))roundClock.elapsed=Math.max(0,(Math.min(checkpoint,now)-start)/1000);
 }
 const complete=Boolean(d.rounds?.find(r=>r.round===d.round)?.adoptionComplete);
 if(valid&&researchAlive(d)&&!complete)roundClock.elapsed=Math.max(0,(now-start)/1000);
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
 const groups=r.groupProgress&&RENEWAL_GROUPS.some(([key])=>key in r.groupProgress)?RENEWAL_GROUPS:RESEARCH_GROUPS;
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
 const v2=d.renewal?.ruleMode==='shared-v2',start=d.renewal?.ruleModeFirstCompleted;
 $('lab-policy-rules-v1').hidden=v2;
 $('lab-policy-rules-v2').hidden=!v2;
 $('lab-policy-parent-rules-v2').hidden=!v2;
 $('lab-policy-parent-update').textContent=v2?'当回ヒートの親モデル・親ルールを更新':'当回ヒートの親モデルを更新';
 const detail=$('lab-policy-parent-update-detail');
 detail.replaceChildren(document.createTextNode('高評価・安定性・独自性の3枠'),node('br'),document.createTextNode(v2?'モデル・ルールを独立して選定':'共通ルールの有効性を検証'));
 $('lab-policy-model-originality').textContent=v2?'モデル構造差20%、予想差80%とする。モデル構造差は使用データ30%、評価方法30%、係数20%、学習範囲10%、学習設定10%とする。予想差は共通12ルールと研究期間の全レースを比較し、本命50%、対抗25%、相手の集合差25%とする。他の8親モデルとの最小の差を独自率（0～1）とし、研究評価×（1＋独自率）÷2を重視する。':oldModelOriginality;
 $('lab-policy-research-program').textContent=v2?'9モデルと共通12ルールによる108理論を検証する。他ヒートの比較用6モデルも含めて並列処理し、学習・検証結果を再利用する。親モデル・親ルールの更新と採用判定を行い、確定保存後は01・03の必要な処理と次回研究を独立して進める。定時起動は停止時の復旧用とする。':oldResearchProgram;
 $('lab-policy-history-v2').hidden=!Number.isInteger(start);
 $('lab-policy-history-v2-title').textContent=Number.isInteger(start)?'R'+start+'　共通12ルール・親ルール制へ移行':'';
 const activeYears=d.renewal?.researchYears||[2020,2021,2022,2023,2024];
 const policy=$('lab-policy-research-years');if(policy)policy.textContent='研究期間｜'+Math.min(...activeYears)+'～'+(validationStart(d)-1)+'年';
}
function renderComparison(d){
 const c=d.comparison,b=$('lab-yearly'),v=$('lab-validation-yearly');b.replaceChildren();v.replaceChildren();
 const periodNote=$('lab-comparison-period-note'),plannedResearch=(d.renewal?.researchYears||[2020,2021,2022,2023,2024]).map(String);
 const notes=[];
 if(c?.adopted&&!c.adopted.sameSnapshot)notes.push('採用理論は採用時の集計結果（再評価待ち）');
 periodNote.hidden=!notes.length;periodNote.textContent=notes.join(' ');
 $('lab-validation-best-label').textContent='選出'+(c?.champion?.theoryNumber?'（'+c.champion.theoryNumber+'）':'');
 $('lab-overall-best-label').textContent='最高'+(c?.validationBest?.champion?.theoryNumber?'（'+c.validationBest.champion.theoryNumber+'）':'');
 $('lab-validation-adopted-label').textContent='採用'+(c?.adopted?.theoryNumber?'（'+c.adopted.theoryNumber+'）':'');
 $('lab-research-highest-label').textContent='最高'+(c?.researchBest?.champion?.theoryNumber?'（'+c.researchBest.champion.theoryNumber+'）':'');
 $('lab-previous-label').textContent="選出"+(c?.champion?.theoryNumber?"（"+c.champion.theoryNumber+"）":"");
 $('lab-best-label').textContent="採用"+(c?.adopted?.theoryNumber?"（"+c.adopted.theoryNumber+"）":"");
 $('lab-selected-heading').textContent='選出理論'+(c?.champion?.theoryNumber?'：'+c.champion.theoryNumber:'');
 $('lab-comparison-label').textContent=c?.label?(/^ラウンド\d+$/.test(c.label)?c.label+' 研究結果':c.label):'研究結果（集計待ち）';
 if(c){
  const ys=Object.keys(c.baseline||{}).sort((a,b)=>Number(a)-Number(b));
  const previous=c.champion,adopted=c.adopted,researchBest=c.researchBest?.champion,validationBest=c.validationBest?.champion;
  const research=ys.filter(y=>isResearchYear(y,d)),validation=ys.filter(y=>isValidationYear(y,d));
  const displayResearch=[...new Set([...plannedResearch,...research])].sort((a,b)=>Number(a)-Number(b));
  const periods=[...displayResearch.map(y=>[y,[y],false,b,!research.includes(y)]),['研究期間',research,true,b],...validation.map(y=>[y,[y],false,v]),['判定期間',validation,true,v],['全期間',ys,false,v]];
  for(const [label,subset,official,target,placeholder] of periods){
   if(placeholder||!subset.length){row(target,[label,...Array(9).fill('―')],official?'lab-period-highlight':undefined);continue;}
   const values=(theory,selected=false)=>{
    const records=theory?.yearly,base=adopted?.yearly;
    const w=overallROI(subset,records,'win'),t=overallROI(subset,records,'tri');
    const sc=periodScore(subset,records);
    if(!selected)return [scoreText(sc),pct(w),pct(t)];
    const highlight=(value,reference,formatted)=>{
     const cell=compare(value,reference);
     return {t:formatted,c:['lab-selected',cell.c].filter(Boolean).join(' ')};
    };
    return [highlight(sc,periodScore(subset,base),scoreText(sc)),pct(w),pct(t)];
   };
   row(target,[label,...values(previous,true),...values(adopted),...values(target===b?researchBest:validationBest)],official?'lab-period-highlight':undefined);
  }
  if(!b.children.length)empty(b,10,'集計待ち');
  if(!v.children.length)empty(v,10,'集計待ち');
 }else{for(const y of plannedResearch)row(b,[y,...Array(9).fill('―')]);row(b,['研究期間',...Array(9).fill('―')],'lab-period-highlight');for(const y of (d.periods?.validationYears||[]))row(v,[y,...Array(9).fill('―')]);row(v,['判定期間',...Array(9).fill('―')],'lab-period-highlight');row(v,['全期間',...Array(9).fill('―')]);}
 renderCandidates();renderCategoryResults(d);
}
function render(d){
 data=d;$('lab-content').hidden=false;
 $('lab-load-status').hidden=true;
 $('lab-status').removeAttribute('aria-description');
 updateSection('progress',[d.round,d.rounds.find(x=>x.round===d.round),d.years,d.candidateEvaluations,d.production,d.state,d.maintenance],()=>renderProgress(d));
 paintResearchState(d);
 updateSection('policy',[d.periods,d.renewal],()=>renderPolicy(d));
 updateSection('comparison',[d.comparison,d.renewal?.researchYears,d.periods?.validationYears],()=>renderComparison(d));
 updateSection('history',[d.history,d.production?.events],()=>{
  renderHistory();
 });
 updateSection('adoption',[d.shadow,d.comparison?.champion?.id,d.comparison?.candidates,d.comparison?.validationYears,d.comparison?.baseline,d.production?.events],()=>renderAdoption(d));
 updateSection('parents',d.renewal,()=>{renderParentPools(d);renderParentRules(d);});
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
$('lab-more').addEventListener('click',()=>{showAll=!showAll;renderCandidates();});$('lab-history-more').addEventListener('click',()=>{historyMode=(historyMode+1)%HISTORY_MODES.length;renderHistory();});refresh();setInterval(refresh,60000);setInterval(()=>{if(data&&!document.hidden)paintRoundTime(data);},1000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden){if(data)paintRoundTime(data);refresh();}});

let chartResizeFrame=0,lastChartWidths='';
window.addEventListener('resize',()=>{
 if(chartResizeFrame)return;
 chartResizeFrame=requestAnimationFrame(()=>{
  chartResizeFrame=0;
  const widths=[$('lab-chart').clientWidth,$('lab-category-distribution').clientWidth,$('lab-validation-distribution')?.clientWidth].join(':');
  if(!data||widths===lastChartWidths)return;
  lastChartWidths=widths;
  renderHistoryChart();renderCategoryDistribution(data);renderCategoryDistribution(data,categoryGroups(data,adoptionMetric),adoptionMetric);
 });
},{passive:true});
