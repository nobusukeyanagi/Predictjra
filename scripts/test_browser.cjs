// Exercise the exact static artifact in an actual headless Chrome browser.
// No third-party browser-testing package is required (Node 24 + CDP).
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const http=require('node:http');
const {spawn}=require('node:child_process');
const assert=require('node:assert/strict');
const root=path.resolve(process.argv[2]||'_site');
const chrome=process.env.CHROME_BIN;
const catalogue=JSON.parse(fs.readFileSync(path.join(root,'data/race_lists/catalogue.json'),'utf8'));
const pct=value=>Number(value||0).toFixed(1)+'%';
const expectedSummary=(summary,annual)=>[
  summary.hits+' / '+(annual?summary.finishedCount:summary.predictedCount),
  pct(summary.winRecovery),pct(summary.triRecovery)
];
const expectedRows=day=>{
  const shard=JSON.parse(fs.readFileSync(path.join(root,'data/race_lists',day.file),'utf8'));
  const entry=shard.days.find(d=>d.date===day.date);
  assert.ok(entry,'catalogue day missing from shard: '+day.date);
  return entry.races.length;
};
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,limit=20000){
  const end=Date.now()+limit;
  do{try{const value=await fn();if(value)return value;}catch(error){}await sleep(50);}while(Date.now()<end);
  throw Error('Browser condition timed out: '+String(fn).slice(0,180));
}
async function main(){
  if(!chrome)throw Error('CHROME_BIN required');
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),'predictjra-chrome-'));
  let failRecent=false;
  const server=http.createServer((req,res)=>{
    if(failRecent&&new URL(req.url,'http://localhost').pathname.endsWith('/recent.json')){
      res.writeHead(503);res.end('Temporary recent outage');return;
    }
    let name=path.resolve(root,'.'+new URL(req.url,'http://localhost').pathname);
    if(name===root)name=path.join(root,'index.html');
    if(!name.startsWith(root+path.sep)){res.writeHead(403);res.end();return;}
    const type={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.json':'application/json; charset=utf-8','.svg':'image/svg+xml'}[path.extname(name)]||'application/octet-stream';
    fs.readFile(name,(error,bytes)=>{res.writeHead(error?404:200,{'Content-Type':type});res.end(error?'Not found':bytes);});
  });
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  const base='http://127.0.0.1:'+server.address().port;
  const child=spawn(chrome,['--headless=new','--no-sandbox','--disable-dev-shm-usage','--no-first-run','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{stdio:'ignore'});
  let socket;
  try{
    const port=await until(()=>{try{return Number(fs.readFileSync(path.join(profile,'DevToolsActivePort'),'utf8').split('\n')[0]);}catch{return 0;}});
    const target=await until(async()=>{const list=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();return list.find(x=>x.type==='page');});
    socket=new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});
    const pending=new Map(),errors=[];let seq=0;
    socket.addEventListener('message',event=>{
      const msg=JSON.parse(String(event.data));
      if(msg.id){const task=pending.get(msg.id);if(task){pending.delete(msg.id);msg.error?task.reject(Error(msg.error.message)):task.resolve(msg.result);}}
      if(msg.method==='Runtime.exceptionThrown')errors.push(msg.params.exceptionDetails.exception?.description||msg.params.exceptionDetails.text);
    });
    const send=(method,params={})=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});socket.send(JSON.stringify({id,method,params}));});
    const evaluate=async expression=>{
      const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
      if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);
      return r.result.value;
    };
    await send('Runtime.enable');await send('Page.enable');await send('Network.enable');
    await send('Network.setBlockedURLs',{urls:['https://api.github.com/*']});
    await send('Emulation.setDeviceMetricsOverride',{width:1280,height:900,deviceScaleFactor:1,mobile:false});
    async function load(suffix){
      await send('Page.navigate',{url:base+suffix});
      await until(async()=>await evaluate('location.href')===base+suffix);
    }
    await load('/index.html');
    const first=await until(()=>evaluate("document.querySelector('#app .race-table tbody tr')?performance.now():null"));
    const complete=await until(()=>evaluate("document.querySelector('#app .year-days[data-ready=true]')&&document.querySelectorAll('#app .year-group').length>=2?performance.now():null"));
    const initial=await evaluate("performance.getEntriesByType('resource').map(r=>new URL(r.name).pathname)");
    assert.ok(initial.some(x=>x.endsWith('/recent.json')));
    assert.ok(initial.some(x=>x.endsWith('/catalogue.json')));
    assert.ok(!initial.some(x=>x.endsWith('/live.json')||x.endsWith('/races.json')||x.includes('/shards/')),'large or monthly payload fetched before user opens date');
    if(catalogue.productionReplay){
      assert.ok(await evaluate("(()=>{const n=document.querySelector('#index-theory-note'),a=document.querySelector('#app');return !!n&&!n.hidden&&n===a.nextElementSibling&&n===a.parentElement.lastElementChild&&n.textContent.includes('予想理論')&&getComputedStyle(n).textAlign==='center';})()"));
    }
    const actualYears=await evaluate("Array.from(document.querySelectorAll('.year-group'),g=>({year:g.dataset.year,summary:Array.from(g.querySelectorAll('.year-heading .summary-value'),v=>v.textContent.trim())}))");
    assert.deepEqual(actualYears,catalogue.years.map(y=>({year:String(y.year),summary:expectedSummary(y.summary,true)})),'annual order or summary mismatch');
    assert.equal(catalogue.version,2);
    assert.equal(Object.hasOwn(catalogue,'recent'),false,'catalogue must not duplicate recent race data');
    const firstDate=catalogue.recentDates[0];
    const initialCard=await evaluate("document.querySelector("+JSON.stringify('[data-day-date="'+firstDate+'"]')+")!==null");
    assert.ok(initialCard,'latest date absent');
    const initialBytes=await evaluate("performance.getEntriesByType('resource').filter(r=>r.name.includes('/race_lists/')).reduce((n,r)=>n+r.encodedBodySize,0)");
    const year=await evaluate("(()=>{const y=[...document.querySelectorAll('.year-group')].at(-1);y.querySelector('.year-toggle').click();return y.dataset.year;})()");
    assert.ok(year);
    await until(()=>evaluate("document.querySelector('#year-days-"+year+"[data-ready=true] .day-card')!==null"));
    await evaluate("document.querySelector('#year-days-"+year+" .day-toggle').click()");
    await until(()=>evaluate("document.querySelector('#year-days-"+year+" .race-table tbody tr')!==null"));
    const shards=await evaluate("performance.getEntriesByType('resource').filter(r=>r.name.includes('/shards/')).length");
    assert.equal(shards,1,'opening a date should fetch one month');
    await evaluate("(()=>{const b=document.querySelector('#year-days-"+year+" .day-toggle');b.click();b.click();})()");
    assert.equal(await evaluate("performance.getEntriesByType('resource').filter(r=>r.name.includes('/shards/')).length"),1);
    const oldest=catalogue.years.find(y=>String(y.year)===year);
    assert.ok(oldest?.days.length,'oldest year missing dates');
    const firstDay=oldest.days[0];
    const daySelector='#year-days-'+year+' [data-day-date="'+firstDay.date+'"]';
    assert.deepEqual(await evaluate("Array.from(document.querySelector("+JSON.stringify(daySelector)+").querySelectorAll('.summary-value'),v=>v.textContent.trim())"),expectedSummary(firstDay.summary,false),'daily summary mismatch');
    assert.equal(await evaluate("document.querySelectorAll("+JSON.stringify(daySelector+' .race-table tbody tr')+").length"),expectedRows(firstDay),'daily race count mismatch');
    const secondDay=oldest.days.find(d=>d.date!==firstDay.date&&d.file===firstDay.file);
    const otherMonth=oldest.days.find(d=>d.file!==firstDay.file);
    const openAndVerify=async day=>{
      const selector='#year-days-'+year+' [data-day-date="'+day.date+'"]';
      const button=JSON.stringify(selector+' .day-toggle');
      assert.equal(await evaluate("(()=>{const b=document.querySelector("+button+");b.focus();return document.activeElement===b&&b.getAttribute('aria-expanded')==='false';})()"),true,'collapsed day button must receive focus: '+day.date);
      // CDP rawKeyDown omits the character event required for native Enter activation.
      // keyDown with CR reproduces the browser's real Enter key sequence.
      await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r',unmodifiedText:'\r'});
      await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
      await until(()=>evaluate("document.querySelector("+button+").getAttribute('aria-expanded')==='true'"));
      await until(()=>evaluate("document.querySelector("+JSON.stringify(selector+' .race-table tbody tr')+")!==null"));
      assert.equal(await evaluate("document.querySelector("+JSON.stringify(selector+' .day-toggle')+").getAttribute('aria-expanded')"),'true');
      assert.equal(await evaluate("document.querySelectorAll("+JSON.stringify(selector+' .race-table tbody tr')+").length"),expectedRows(day));
      assert.deepEqual(await evaluate("Array.from(document.querySelector("+JSON.stringify(selector)+").querySelectorAll('.summary-value'),v=>v.textContent.trim())"),expectedSummary(day.summary,false));
    };
    if(secondDay){
      await openAndVerify(secondDay);
      assert.equal(await evaluate("performance.getEntriesByType('resource').filter(r=>r.name.includes('/shards/')).length"),1,'same month should reuse one request');
    }
    if(otherMonth){
      await openAndVerify(otherMonth);
      assert.equal(await evaluate("performance.getEntriesByType('resource').filter(r=>r.name.includes('/shards/')).length"),2,'different month should fetch exactly one additional shard');
    }
    await evaluate("document.querySelector("+JSON.stringify('.year-group[data-year="'+year+'"] .year-toggle')+").click()");
    assert.equal(await evaluate("document.getElementById('year-days-"+year+"').hidden"),true);
    await evaluate("document.querySelector("+JSON.stringify('.year-group[data-year="'+year+'"] .year-toggle')+").click()");
    assert.equal(await evaluate("document.getElementById('year-days-"+year+"').hidden"),false);
    assert.equal(await evaluate("document.querySelectorAll("+JSON.stringify(daySelector+' .race-table tbody tr')+").length"),expectedRows(firstDay),'year reopen lost day table');
    const recentRowsExpr="Array.from(document.querySelectorAll("+JSON.stringify('[data-day-date="'+firstDate+'"] .race-table tr')+"),r=>Array.from(r.cells,c=>c.textContent.trim()))";
    const desktopRows=await evaluate(recentRowsExpr);
    assert.ok(await evaluate("(()=>{const h=document.querySelector('.site-header'),w=h.querySelector('.site-title-wrap'),t=w.querySelector('.site-title'),b=w.querySelector('.site-info-button'),hr=h.getBoundingClientRect(),tr=t.getBoundingClientRect(),br=b.getBoundingClientRect(),wr=w.getBoundingClientRect();return Math.abs((wr.left+wr.right)/2-(hr.left+hr.right)/2)<=1&&tr.right<=br.left+1&&br.right<=innerWidth+1&&getComputedStyle(t).textAlign==='center'&&Math.abs(br.width-32)<=1})()"),'original centered header layout');
    assert.ok(desktopRows.length>1,'desktop recent table missing');
    const desktop=await evaluate("document.querySelector('.race-table').getBoundingClientRect().width");
    // Collapsed table borders can contribute a fractional CSS pixel.
    // Keep the declared width contract exact; allow only subpixel rounding in layout.
    const declared=await evaluate("parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--race-table-width'))");
    assert.equal(declared,870);
    assert.ok(Math.abs(desktop-declared)<=1,'Unexpected rendered table width: '+desktop);
    assert.ok(await evaluate("(()=>{const scrollers=[...document.querySelectorAll('#app .table-scroll')].filter(x=>x.clientWidth>0);return scrollers.length>0&&scrollers.every(x=>x.scrollWidth<=x.clientWidth&&getComputedStyle(x).scrollbarWidth==='none')})()"),'all visible desktop prediction cards fit without horizontal overflow');
    assert.equal(await evaluate("getComputedStyle(document.querySelector('.race-table .column-row th:nth-child(2)')).textAlign"),'center');
    await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
    await load('/index.html?mobile=1');
    const mobile=await until(()=>evaluate("document.querySelector('#app .race-table tbody tr')?performance.now():null"));
    assert.ok(await evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'),'mobile body overflow');
    assert.ok(await evaluate("(()=>{const h=document.querySelector('.site-header'),w=h.querySelector('.site-title-wrap'),t=w.querySelector('.site-title'),b=w.querySelector('.site-info-button'),hr=h.getBoundingClientRect(),tr=t.getBoundingClientRect(),br=b.getBoundingClientRect(),wr=w.getBoundingClientRect();return Math.abs((wr.left+wr.right)/2-(hr.left+hr.right)/2)<=1&&tr.right<=br.left+1&&br.right<=innerWidth+1&&getComputedStyle(t).textAlign==='center'&&Math.abs(br.width-32)<=1})()"),'original centered header layout');
    assert.deepEqual(await evaluate(recentRowsExpr),desktopRows,'mobile and desktop race table content differs');
    assert.ok(await evaluate("document.querySelector('.race-table').getBoundingClientRect().width>window.innerWidth"),'mobile table should preserve columns in horizontal scroll');
    assert.ok(await evaluate("(()=>{const s=document.querySelector('#app .table-scroll');s.scrollLeft=100;const ok=s.scrollLeft>0&&getComputedStyle(s).scrollbarWidth==='none'&&getComputedStyle(s).overflowX==='auto';s.scrollLeft=0;return ok})()"),'mobile prediction tables remain scrollable without visible scrollbars');
    await until(()=>evaluate("document.querySelectorAll('#app .year-group').length>=2"));
    const mobileYears=await evaluate("Array.from(document.querySelectorAll('.year-group'),g=>({year:g.dataset.year,summary:Array.from(g.querySelectorAll('.year-heading .summary-value'),v=>v.textContent.trim())}))");
    assert.deepEqual(mobileYears,actualYears,'mobile and desktop annual summaries differ');
    // Unopened lazy day cards and opened/collapsed cards must fill their parent equally.
    await until(()=>evaluate("document.querySelectorAll('#app .day-card[data-day-date]').length>=2"));
    const cardWidths=await evaluate("(()=>{const cards=[...document.querySelectorAll('#app .day-card[data-day-date]')].filter(c=>c.getBoundingClientRect().width>0);return {count:cards.length,collapsed:cards.some(c=>c.classList.contains('is-collapsed')),full:cards.every(c=>Math.abs(c.getBoundingClientRect().width-c.parentElement.clientWidth)<=1)}})()");
    assert.ok(cardWidths.count>=2&&cardWidths.collapsed&&cardWidths.full,'every visible mobile day card must fill its parent');
    assert.ok(await evaluate("(()=>{const c=document.querySelector('#app .day-card[data-day-date]:not(.is-collapsed)'),b=c.querySelector('.day-toggle'),before=c.getBoundingClientRect().width;b.click();const after=c.getBoundingClientRect().width;b.click();return Math.abs(before-after)<=1&&Math.abs(c.getBoundingClientRect().width-before)<=1})()"),'mobile collapse must not change card width');
    // A deterministic badge fixture tests the stacking contract even before results arrive.
    const ringLayers=await evaluate("(()=>{const sc=document.querySelector('.race-table tbody tr'),cell=sc.cells[5],badge=document.createElement('span');badge.className='horse-box result-role-main frame-1';badge.textContent='1';cell.append(badge);const s=getComputedStyle(badge),fixed=getComputedStyle(sc.cells[0]),r={badge:Number(s.zIndex),fixed:Number(fixed.zIndex),isolated:s.isolation,inner:getComputedStyle(badge,'::before').content,outer:getComputedStyle(badge,'::after').content,opaque:fixed.backgroundColor!=='rgba(0, 0, 0, 0)'};badge.remove();return r})()");
    assert.ok(ringLayers.isolated==='isolate'&&ringLayers.badge<ringLayers.fixed&&ringLayers.inner!=='none'&&ringLayers.outer!=='none'&&ringLayers.opaque,'both rings must stay behind the sticky race column');
    await send('Emulation.setDeviceMetricsOverride',{width:1280,height:900,deviceScaleFactor:1,mobile:false});
    failRecent=true;
    await load('/index.html?recent-outage=1');
    const recentSelector='[data-day-date="'+firstDate+'"] .race-table tbody tr';
    await until(()=>evaluate("document.querySelector("+JSON.stringify(recentSelector)+")!==null"));
    assert.equal(await evaluate("document.querySelectorAll("+JSON.stringify(recentSelector)+").length"),expectedRows(catalogue.years[0].days.find(d=>d.date===firstDate)),'recent outage recovery rows');
    assert.ok(await evaluate("performance.getEntriesByType('resource').some(r=>r.name.includes('/shards/'))"),'missing recent should recover via a shard');
    failRecent=false;
    await load('/logic-lab.html');
    await until(()=>evaluate("!document.getElementById('lab-content').hidden&&document.querySelector('#lab-history tr')!==null"));
    assert.equal(await evaluate("document.getElementById('lab-history').closest('.lab-panel').querySelector('h2').textContent"),'判定履歴');
    assert.deepEqual(await evaluate("(()=>{const b=document.querySelector('.site-info-button'),s=getComputedStyle(b);return [s.width,s.height,s.borderRadius,getComputedStyle(b.querySelector('svg')).width]})()"),['32px','32px','6px','20px']);
    assert.ok(await evaluate("(()=>{const p=document.getElementById('lab-research-policy'),current=p.textContent;return !current.includes('既存理論')&&!current.includes('拡張理論')&&['高評価','安定性','独自性'].every(x=>[...p.querySelectorAll('dt')].some(d=>d.textContent===x))&&!['モデル','ルール','理論'].some(x=>[...p.querySelectorAll('dt')].some(d=>d.textContent===x))&&[...p.querySelectorAll('p')].some(e=>e.querySelector('strong')?.textContent==='モデルの生成'&&e.textContent.includes('モデルとは、'))&&[...p.querySelectorAll('p')].some(e=>e.querySelector('strong')?.textContent==='ルールの構成'&&e.textContent.includes('ルールとは、'))&&current.includes('新馬戦を除く')&&p.querySelectorAll('.lab-policy-conditions li').length===2})()"),"current renewal policy and two adoption conditions");
    assert.ok(await evaluate("(()=>{const titles=id=>[...document.querySelectorAll('#'+id+' h3')].map(h=>h.textContent);const p=document.getElementById('lab-research-policy'),o=document.getElementById('lab-system-operation'),h=document.getElementById('lab-policy-history');return p.nextElementSibling===o&&o.nextElementSibling===h&&h===h.parentElement.lastElementChild&&JSON.stringify(titles(p.id))===JSON.stringify(['1. 研究期間と判定期間','2. 評価方法と比較対象','3. 理論の生成と検証','4. 親モデルの選定と更新','5. 採用判定と予想公開'])&&JSON.stringify(titles(o.id))===JSON.stringify(['1. 競走データの取得・検証・補完','2. 実行プログラムと処理の流れ'])&&h.querySelector('h2').textContent==='研究方針の変更履歴'})()"),"three distinct policy, operation and history panels");
    assert.ok(await evaluate("(()=>{const p=document.getElementById('lab-policy-history'),h=p.querySelector('h2');const entries=[];for(let el=h.nextElementSibling;el&&!el.matches('h3');el=el.nextElementSibling)if(el.matches('p')&&!el.hidden)entries.push(el.querySelector('strong')?.textContent||'');return entries.length===(document.getElementById('lab-policy-history-v2')?.hidden===false?13:12)&&['L0　','第1ラウンド　','第16ラウンド　','第21ラウンド　','第71ラウンド　','第92ラウンド　','第112ラウンド　','第184ラウンド　','第189ラウンド　','第192ラウンド　','第201ラウンド　','第208ラウンド　'].every((prefix,i)=>entries[i]?.startsWith(prefix))&&h.nextElementSibling.textContent.includes('既存理論とした。')&&h.nextElementSibling.nextElementSibling.textContent.includes('拡張理論を導入した。')&&!p.querySelector('dl')})()"),"chronological R0 to R201 policy history");
    assert.ok(await evaluate("(()=>{const p=document.querySelector('.lab-policy');return !/\\d+件/.test(p.textContent)&&!document.getElementById('lab-overall-period')&&!document.body.textContent.includes('最高理論は記録時点の判定期間の集計結果を表示。')})()"),'theory counts use consistent units and redundant adoption note is absent');
    assert.ok(await evaluate("(()=>{const root=document.getElementById('lab-policy-history'),h=root.querySelector('h2');const entries=[];for(let p=h.nextElementSibling;p&&!p.matches('h3');p=p.nextElementSibling)if(p.matches('p')&&!p.hidden&&!p.querySelector('strong')?.textContent.startsWith('L0'))entries.push(p);return entries.length===(document.getElementById('lab-policy-history-v2')?.hidden===false?12:11)&&entries.every(p=>{const e=p.querySelector('.lab-history-effect');return e&&e.textContent.length>20&&!e.textContent.startsWith('期待する効果')&&e.textContent.endsWith('期待した。')&&getComputedStyle(e).display==='block'})})()"),"all expected benefits remain without redundant heading");
    const policyLayout=await evaluate("(()=>{const root=document.getElementById('lab-content'),headings=[...root.querySelectorAll('.lab-policy p>strong:first-child')].filter(x=>!x.closest('[hidden]')),defs=[...root.querySelectorAll('.lab-policy dl dt')].filter(x=>!x.closest('[hidden]'));return {headings:headings.length,vertical:headings.every(x=>getComputedStyle(x).display==='block'),definitions:defs.every(x=>{const a=x.getBoundingClientRect(),b=x.nextElementSibling.getBoundingClientRect();return b.top>=a.bottom-1&&Math.abs(a.left-b.left)<1}),colonFree:![...root.querySelectorAll('.lab-policy')].map(p=>p.textContent).join('').replace(root.querySelector('#lab-raw-racing').textContent,'').includes('：'),pageWording:![...root.querySelectorAll('.lab-policy')].some(p=>p.innerText.includes('サイト'))}})()");
    assert.ok(policyLayout.headings>0&&policyLayout.vertical&&policyLayout.definitions&&policyLayout.colonFree&&policyLayout.pageWording,'policy prose must use stacked headings and page wording');
    const nestedPolicyCheck="(()=>{const root=document.getElementById('lab-content'),lists=[...root.querySelectorAll('.lab-policy-nested')].filter(x=>!x.closest('[hidden]'));const counts=document.getElementById('lab-policy-parent-rules-v2')?.hidden===false?[3,3,5]:[3,5];return lists.length===counts.length&&lists.every((list,i)=>{const heading=list.previousElementSibling,offset=list.getBoundingClientRect().left-heading.getBoundingClientRect().left;return list.querySelectorAll('dt').length===counts[i]&&Math.abs(offset-parseFloat(getComputedStyle(list).fontSize))<1&&list.getBoundingClientRect().right<=heading.getBoundingClientRect().right+1})&&[...root.querySelectorAll('.lab-policy-deflist:not(.lab-policy-nested)')].filter(x=>!x.closest('[hidden]')).every(list=>Math.abs(list.getBoundingClientRect().left-list.closest('.lab-policy').querySelector('h2').getBoundingClientRect().left)<1)})()";
    assert.ok(await evaluate(nestedPolicyCheck),'only subordinate policy definitions are indented by one character');
    const programCheck="(()=>{const p=document.querySelector('.lab-policy-programs'),flow=document.querySelector('.lab-program-flow'),rows=[...p.querySelectorAll('dt')];return {entries:rows.map(x=>[x.querySelector('.lab-program-name').textContent,x.querySelector('.lab-program-timing').textContent]),aligned:rows.every(x=>{const a=x.querySelector('.lab-program-name').getBoundingClientRect(),b=x.querySelector('.lab-program-timing').getBoundingClientRect(),r=x.getBoundingClientRect();return x.textContent===x.querySelector('.lab-program-name').textContent+'｜'+x.querySelector('.lab-program-timing').textContent&&getComputedStyle(x).display==='block'&&getComputedStyle(x.querySelector('.lab-program-timing')).fontWeight===getComputedStyle(x.querySelector('.lab-program-name')).fontWeight&&b.right<=r.right+1}),fits:p.scrollWidth<=p.clientWidth,routeCount:flow?flow.querySelectorAll('.lab-program-route').length:0,details:rows.every(x=>x.nextElementSibling.matches('dd')&&x.nextElementSibling.textContent.length>30)}})()";
    const programExpected=[["01 ページ公開","公開対象の変更時等"],["02 理論研究","連続実行・3:17・11:17・19:17"],["03 予想再構築","採用・データ更新時等"],["04 最新データ取得","3:17・11:17・19:17"],["05 競走データ補完","毎週月曜5:17・欠損検出時"],["06 システム保守","毎週月曜5:17・手動"]];
    const checkPrograms=x=>{assert.deepEqual(x.entries,programExpected);assert.ok(x.aligned&&x.fits&&x.routeCount===0&&x.details,'program documentation shows inline schedules without flow diagram')};
    checkPrograms(await evaluate(programCheck));
    assert.ok(await evaluate("(()=>{const panels=[...document.querySelectorAll('.lab-policy')];return panels.every(p=>[...p.querySelectorAll('h2,h3,dt,strong')].every(x=>!/[（）()]/.test(x.textContent)))&&panels.some(p=>p.textContent.includes('5分類27項目'))&&panels.some(p=>p.textContent.includes('2020～2024年'))})()"),'policy headings omit parentheticals while explanatory details remain');
    assert.ok(await evaluate("(()=>{const p=document.querySelector('.lab-policy');return !p.querySelector('table:not(#lab-theory-matrix),.lab-policy-periods,.lab-policy-formula')&&[...p.querySelectorAll('.lab-policy-block')].every(x=>x.closest('.lab-policy-flow'))&&document.querySelector('#lab-policy-research-years').matches('p>strong')&&['回収率','評価','取得対象項目'].every(t=>[...document.querySelectorAll('.lab-policy p>strong')].some(x=>x.textContent===t))})()"),'policy boxes are confined to the flow diagram and numbering matrix; all other explanations use text headings');
    assert.ok(await evaluate("(()=>{const t=document.getElementById('lab-theory-matrix');const roles=[...t.querySelectorAll('.lab-matrix-role-cell')].map(c=>c.textContent);const values=[...t.querySelectorAll('tbody td')].map(c=>Number(c.textContent));const header=t.tHead.rows[0].cells[0],standard=document.querySelector('.lab-candidate-table th');return roles.join(',')===['高評価','安定性','独自性','高評価','安定性','独自性','高評価','安定性','独自性','―','―','―'].join(',')&&values.length===108&&new Set(values).size===108&&Math.min(...values)===1&&Math.max(...values)===108&&getComputedStyle(header).backgroundColor===getComputedStyle(standard).backgroundColor&&getComputedStyle(header).fontSize===getComputedStyle(standard).fontSize})()"),'theory matrix uses shared table design and correct role labels');
    const cycle=await evaluate("(()=>{const flow=document.querySelector('.lab-policy-flow'),current=[...flow.querySelectorAll('[data-cycle=current] strong')].map(x=>x.textContent);return {current,previous:flow.querySelectorAll('[data-cycle=previous]').length,unique:new Set(current).size===3,next:flow.querySelectorAll('[data-cycle=next]').length,branches:[...flow.querySelectorAll('.lab-policy-branch')].map(x=>x.dataset.cycle),oneWinner:flow.querySelector('.lab-policy-flow-start strong').textContent==='108理論を検証'&&flow.querySelector('[data-cycle=adoption]>.lab-policy-block strong').textContent==='研究評価1位を採用理論と比較',independent:flow.querySelector('[data-cycle=next] strong').textContent==='次回ラウンド'&&(flow.textContent.includes('当回ヒートの親モデルを更新')||flow.textContent.includes('当回ヒートの親モデル・親ルールを更新')),allocation:[...flow.querySelectorAll('[data-cycle=current] .lab-cycle-count')].every(x=>x.textContent.endsWith('36理論')&&getComputedStyle(x).whiteSpace==='nowrap'&&x.scrollWidth<=x.clientWidth+1)&&[...flow.querySelectorAll('[data-cycle=current]')].every(x=>x.textContent.includes('3モデル × 12ルール')),fits:flow.scrollWidth<=flow.clientWidth+1}})()");
    assert.deepEqual(cycle.current,['継承36理論','進化36理論','探索36理論']);
    assert.ok(cycle.previous===0&&cycle.unique&&cycle.next===1,'start with three categories and consolidate parents in inheritance');
    assert.ok(await evaluate("(()=>{const root=document.querySelector('.lab-policy'),h=[...root.querySelectorAll('h3')].find(x=>x.textContent.startsWith('3.'));return h.nextElementSibling.matches('p')&&h.nextElementSibling.textContent.startsWith('理論とは、')&&!h.nextElementSibling.querySelector('strong')&&h.nextElementSibling.nextElementSibling.matches('.lab-policy-flow')&&!root.textContent.includes('ラウンド1から指数算出')&&!root.textContent.includes('本番反映')})()"),'policy flow must come first and terminology must be consistent');
    assert.deepEqual(cycle.branches,['inheritance','adoption']);
    assert.ok(await evaluate("(()=>{const next=document.querySelector('.lab-cycle-next'),r=[...document.querySelectorAll('.lab-cycle-outcomes .lab-policy-block')],a=next.getBoundingClientRect();return r.every(el=>{const b=el.getBoundingClientRect();return Math.abs(a.top-b.top)<1&&Math.abs(a.height-b.height)<1})&&getComputedStyle(document.querySelector('[data-cycle=inheritance] .lab-policy-block')).backgroundColor===getComputedStyle(next).backgroundColor})()"),'next round and outcomes share the same row height');
    assert.ok(cycle.oneWinner&&cycle.independent&&cycle.allocation&&cycle.fits,'research cycle must show correct quotas and independent branches');
    const candidateLayout=await evaluate("(()=>{const original=data,old=showAll;const sample={id:'fixture',theoryNumber:'L1-01',category:'selection-evolve',spec:{family:'index',main:'formula',winPower:1,delta:0}};data={...data,comparison:{...data.comparison,candidates:[sample]}};showAll=true;renderCandidates();const rows=[...document.querySelectorAll('#lab-candidates tr')],first=rows[0],details=first.querySelector('details'),summary=details.querySelector('summary');const result={cols:first.cells.length,heading:first.cells[5].querySelector('.lab-theory-description').textContent,summary:summary.textContent,closed:!details.open,hidden:getComputedStyle(details.querySelector('.lab-theory-features')).display!=='none'&&details.querySelector('.lab-theory-features').getBoundingClientRect().height===0};details.open=true;result.expanded=details.querySelector('.lab-theory-features').getBoundingClientRect().height>0;data=original;showAll=old;renderCandidates();return result})()");
    assert.equal(candidateLayout.cols,6);
    assert.ok(await evaluate("(()=>{const cells=[...document.querySelectorAll('#lab-candidates tr')].filter(r=>r.cells.length===6).map(r=>r.cells[1]);return cells.length>0&&cells.every(c=>getComputedStyle(c).fontWeight==='700')})()"),'candidate theory numbers are bold');
    assert.deepEqual(await evaluate("Array.from(document.querySelectorAll('.lab-candidate-table thead th'),x=>x.textContent)"),['順位','理論番号','研究評価','単勝','三連単','研究理論']);
    assert.deepEqual(await evaluate("Array.from(document.querySelectorAll('.lab-yearly-table'),t=>Array.from(t.tHead.rows[1].cells,c=>c.textContent))"),[Array.from({length:3},()=>['研究評価','単勝','三連単']).flat(),Array.from({length:3},()=>['判定評価','単勝','三連単']).flat()]);
    const reorderedMetrics=await evaluate("(()=>{const original=data;const c={theoryNumber:'L1-01',score:80,yearly:{2022:{winStake:100,triStake:100,winROI:90,triROI:70},2025:{winStake:100,triStake:100,winROI:60,triROI:40}}};const fixture={...data,periods:{...data.periods,researchYears:[2022]},comparison:{...data.comparison,baseline:{2022:{},2025:{}},champion:c,adopted:c,researchBest:{champion:c},validationBest:{champion:c},candidates:[c]}};data=fixture;renderComparison(fixture);const result={candidate:[...document.querySelector('#lab-candidates tr').cells].slice(2,5).map(x=>x.textContent),research:[...[...document.querySelectorAll('#lab-yearly tr')].find(r=>r.cells[0].textContent==='2022').cells].slice(1,4).map(x=>x.textContent),validation:[...document.querySelector('#lab-validation-yearly tr').cells].slice(1,4).map(x=>x.textContent),expected:[scoreText(80),pct(90),pct(70)],expectedCheck:[scoreText(50),pct(60),pct(40)]};data=original;renderComparison(original);return result})()");
    assert.deepEqual(reorderedMetrics.candidate,reorderedMetrics.expected);
    assert.deepEqual(reorderedMetrics.research,reorderedMetrics.expected);
    assert.deepEqual(reorderedMetrics.validation,reorderedMetrics.expectedCheck);
    assert.ok(await evaluate("(()=>{const saved=data,c={yearly:{2022:{winStake:100,triStake:100,winROI:90,triROI:70}}};const fixture={...saved,renewal:{...saved.renewal,researchYears:[2020,2021,2022,2023,2024]},comparison:{...saved.comparison,baseline:{2022:{}},champion:c,adopted:c,researchBest:{champion:c}}};data=fixture;renderComparison(fixture);const rows=[...document.querySelectorAll('#lab-yearly tr')].map(r=>[...r.cells].map(x=>x.textContent)),note=document.getElementById('lab-comparison-period-note');const ok=rows.map(r=>r[0]).join(',')==='2020,2021,2022,2023,2024,研究期間'&&[0,1,3,4].every(i=>rows[i].slice(1).every(v=>v==='―'))&&rows[2][1]==='80.00'&&rows[5][1]==='80.00'&&!note.textContent.includes('研究期間・全期間の集計')&&!note.textContent.includes('未検証年は―。');data=saved;renderComparison(saved);return ok})()"),'future-year rows reserve space without fabricating results or changing historic totals');
    assert.equal(candidateLayout.heading,'既存進化 ｜ 既存指数 ｜ ');
    assert.equal(candidateLayout.summary,'詳細');
    assert.ok(candidateLayout.closed&&candidateLayout.expanded);
    assert.deepEqual(await evaluate("RESEARCH_GROUPS.map(g=>g[2])"),['#218477','#465CB5','#A34E85','#B58A24'],'research colors follow hue order starting at teal');
    const yearlyStyle=await evaluate("(()=>{const saved=data,all=showAll,historyAll=historyMode;const make=(w,t)=>({yearly:Object.fromEntries([2022,2023,2025,2026].map(y=>[y,{winStake:100,triStake:100,winROI:w,triROI:t}]))});const selected=make(100,80),adopted=make(70,60);const fixture={...data,comparison:{...data.comparison,baseline:{2022:{},2023:{},2025:{},2026:{}},champion:selected,adopted,researchBest:{champion:selected},validationBest:{champion:selected},candidates:Array.from({length:108},(_,i)=>({...selected,id:'test-'+i,category:'selection-evolve',theoryNumber:'L184-'+(i+1)}))},history:Array.from({length:183},(_,i)=>({round:i+1,champion:{}}))};data=fixture;showAll=false;historyMode=0;renderComparison(fixture);renderHistory();const buttons=[document.getElementById('lab-more').textContent,document.getElementById('lab-history-more').textContent];const read=id=>[...document.getElementById(id).rows].map(r=>({label:r.cells[0].textContent,height:r.getBoundingClientRect().height,weights:[...r.cells].map(c=>getComputedStyle(c).fontWeight),colors:[...r.cells].map(c=>getComputedStyle(c).color),fill:[...r.cells].map(c=>getComputedStyle(c).backgroundColor)}));const research=read('lab-yearly'),validation=read('lab-validation-yearly');showAll=true;historyMode=1;renderCandidates();renderHistory();buttons.push(document.getElementById('lab-more').textContent,document.getElementById('lab-history-more').textContent);data=saved;showAll=all;historyMode=historyAll;renderComparison(saved);renderHistory();return {research,validation,buttons}})()");
    assert.deepEqual(yearlyStyle.buttons,['全108理論表示','最新3ラウンド表示','上位3理論表示','全183ラウンド表示']);
    const historyCycle=await evaluate("(()=>{const saved=data,mode=historyMode;data={...saved,history:Array.from({length:238},(_,i)=>({round:i+1,champion:{theoryNumber:'L'+(i+1)+'-01',score:80,totalScore:80,yearly:{2025:{winStake:100,triStake:100,winROI:80,triROI:80}}}}))};historyMode=0;renderHistory();const button=document.getElementById('lab-history-more'),host=document.getElementById('lab-chart'),read=()=>({label:button.textContent,rounds:[...document.getElementById('lab-history').rows].map(r=>Number(r.cells[0].textContent.split('-')[0].slice(1))),points:host.querySelector('polyline')?.getAttribute('points').split(' ').length,first:Number([...host.querySelectorAll('svg text')].find(t=>t.getAttribute('y')==='170')?.textContent),last:Number([...host.querySelectorAll('svg text')].filter(t=>t.getAttribute('y')==='170').at(-1)?.textContent)});const states=[read()];for(let i=0;i<5;i++){button.click();states.push(read())}historyMode=2;renderHistory();renderHistoryChart();const redraw=read();data=saved;historyMode=mode;renderHistory();return {states,redraw}})()");
    const expectedHeat=heat=>Array.from({length:38},(_,i)=>201+i).filter(n=>(n-201)%3===heat).reverse();
    assert.deepEqual(historyCycle.states.map(s=>s.label),['最新3ラウンド表示','全238ラウンド表示','ヒートA13ラウンド表示','ヒートB13ラウンド表示','ヒートC12ラウンド表示','最新3ラウンド表示']);
    assert.deepEqual(historyCycle.states.map(s=>s.rounds),[[238,237,236],Array.from({length:238},(_,i)=>238-i),expectedHeat(0),expectedHeat(1),expectedHeat(2),[238,237,236]]);
    assert.deepEqual(historyCycle.states.map(s=>s.points),[238,238,13,13,12,238]);
    assert.deepEqual(historyCycle.states.map(s=>[s.first,s.last]),[[1,238],[1,238],[201,237],[202,238],[203,236],[1,238]]);
    assert.deepEqual(historyCycle.redraw,historyCycle.states[2],'heat filter survives chart redraw');
    for(const r of [...yearlyStyle.research,...yearlyStyle.validation]){
        assert.deepEqual(r.weights,Array.from({length:10},(_,i)=>i===0||i%3===1?'700':'400'));
        assert.deepEqual(r.colors,Array.from({length:10},(_,i)=>i===1&&!['2020','2021','2024'].includes(r.label)?'rgb(179, 38, 30)':'rgb(24, 32, 28)'));
        assert.ok(r.fill.every(c=>c===(['研究期間','判定期間'].includes(r.label)?'rgb(255, 246, 214)':'rgba(0, 0, 0, 0)')));
        assert.ok(Math.abs(r.height-yearlyStyle.research[0].height)<1);
    }
    const ratios=await evaluate("(()=>{const widths=s=>[...document.querySelectorAll(s)].map(x=>x.getBoundingClientRect().width);const y=document.querySelector('.lab-yearly-table');return {candidate:widths('.lab-candidate-table thead th'),year:y.getBoundingClientRect().width/10,decision:widths('.lab-historical-table thead th')}})()");
    assert.ok(ratios.candidate.length===6&&ratios.candidate.every((w,i)=>Math.abs(w-ratios.year*(i===5?5:1))<1.5),'research table widths must use the yearly table unit');
    assert.ok(ratios.decision.length===5&&ratios.decision.every((w,i)=>Math.abs(w-ratios.year*(i===4?6:1))<1.5),'decision table widths must use the yearly table unit');
    assert.deepEqual(await evaluate("Array.from(document.querySelectorAll('.lab-historical-table thead th'),x=>x.textContent)"),['評価','判定','選出','採用','判定項目']);
    assert.deepEqual(await evaluate("Array.from(document.querySelectorAll('.lab-historical-table tbody tr'),r=>[r.cells[0].textContent,r.cells[4].textContent])"),[['研究評価','選出理論の研究評価が採用理論を上回る'],['判定評価','選出理論の判定評価が採用理論を上回る']]);
    assert.deepEqual(await evaluate("Array.from(document.querySelectorAll('.lab-parent-table:not(.lab-rule-table) thead tr:first-child th'),x=>x.textContent)"),['ヒート','高評価','安定性','独自性']);
    assert.ok(await evaluate("document.getElementById('lab-selected-heading').nextElementSibling.id==='lab-category-distribution'"),'research points directly under selected theory');
    assert.ok(await evaluate("(()=>{const values=[];const walk=o=>{if(!o||typeof o!=='object')return;for(const [k,v] of Object.entries(o)){if(k==='theoryNumber'&&typeof v==='string')values.push(v);else walk(v)}};walk(data);return values.length>0&&values.every(x=>!/^R[0-9]/.test(x))&&values.some(x=>/^L[0-9]/.test(x))})()"),'public theory labels use L, not R');
    assert.ok(await evaluate("(()=>{const t=document.querySelector('.lab-rule-table'),m=document.querySelector('.lab-parent-table:not(.lab-rule-table)');if(!t||t.closest('[hidden]'))return true;const head=x=>[...x.tHead.rows[1].cells].map(c=>c.textContent);return JSON.stringify(head(t))===JSON.stringify(head(m).map(x=>x==='理論番号'?'ルール番号':x))&&[...t.tBodies[0].rows].every(r=>r.cells.length===10&&[1,4,7].every(i=>{const s=r.cells[i].querySelector('strong');return s&&getComputedStyle(s).fontWeight==='700'&&/^(R[0-9]+-(0[1-9]|1[0-2])|―)$/.test(s.textContent)})&&[2,3,5,6,8,9].every(i=>getComputedStyle(r.cells[i]).fontWeight==='400'))})()"),'parent rule numbering, representative metrics and same ten-column format');

    assert.ok(await evaluate("(()=>{const p=document.querySelector('.lab-policy');return p.textContent.includes('計9モデル')&&p.textContent.includes('当回ヒートの3枠のみ')&&['高評価','安定性','独自性'].every(t=>[...p.querySelectorAll('dt')].some(x=>x.textContent===t))})()"),"heat-local parent selection terminology");
    const parentRaw=await evaluate("(()=>{renderRawRacing({publishedAt:'2026-12-15T00:00:00Z',rawRacing:{coverage:{years:{2022:{expected:100,complete:95},2020:{expected:100,complete:99}}}},periods:{priorHistory:{checked:98,horses:100,acquiredRaces:199,expectedRaces:200}}});const raw=document.getElementById('lab-raw-racing'),heading=document.querySelector('#lab-system-operation h3');let within=false;for(let el=heading.nextElementSibling;el&&!el.matches('h3');el=el.nextElementSibling)if(el===raw)within=true;const result={raw:[...raw.children].map(x=>x.textContent),within,plain:!raw.querySelector('table')&&!document.querySelector('.lab-raw-table')&&!document.querySelector('#lab-raw-status')};renderRawRacing(data);return result})()");

    const nineLayout=await evaluate("(()=>{const original=data;const parents=Object.fromEntries(['score','stability','expansion'].map(role=>[role,[0,1,2].map(i=>({theoryNumber:'L184-01',researchScore:95.32,checkScore:71.45}))]));renderParentPools({renewal:{parents,heatRounds:{A:{round:201,active:true},B:{round:null,active:false},C:{round:null,active:false}}}});const t=document.querySelector('.lab-parent-table'),rows=[...t.tBodies[0].rows];const out={labels:rows.map(r=>r.cells[0].querySelector('strong').textContent),rounds:rows.map(r=>r.cells[0].querySelector('span').textContent),count:rows.map(r=>r.cells.length),values:[...rows[0].cells].slice(1,4).map(c=>c.textContent),normal:getComputedStyle(rows[0].cells[1].querySelector('strong')).fontWeight,inline:rows.every(r=>{const a=r.cells[0].querySelector('strong').getBoundingClientRect(),b=r.cells[0].querySelector('span').getBoundingClientRect();return Math.abs(a.top-b.top)<5&&b.left>=a.right}),active:rows.map(r=>r.classList.contains('lab-heat-active')),headers:[...t.tHead.rows[1].cells].map(c=>c.textContent)};renderParentPools(original);return out})()");
    assert.deepEqual(nineLayout.labels,['A','B','C']);
    assert.deepEqual(nineLayout.rounds,['201','―','―']);
    assert.deepEqual(nineLayout.count,Array(3).fill(10));
    assert.deepEqual(nineLayout.values,['L184-01','95.32','71.45']);
    assert.deepEqual(nineLayout.headers,Array.from({length:3},()=>['理論番号','研究評価','判定評価']).flat());
    assert.equal(nineLayout.normal,'700');assert.ok(nineLayout.inline);assert.deepEqual(nineLayout.active,[true,false,false]);
    assert.deepEqual(parentRaw.raw,['更新日時：2026/12/15 09:00:00','2020年：99.00%','2022年：95.00%','過去走競走馬情報：98.00%','過去走競走結果：99.50%']);
    const emphasis=await evaluate("(()=>{const saved=data,all=historyMode;data={...saved,history:[{round:201,candidateCount:108,durationSeconds:845,adoptionStatus:'promoted',champion:{theoryNumber:'L201-01',score:90,totalScore:80,yearly:{2025:{winStake:100,triStake:100,winROI:70,triROI:90}}},categoryCheckMedians:Object.fromEntries(RENEWAL_GROUPS.map(([k],i)=>[k,60+i+.25]))},{round:200,candidateCount:108,adoptionStatus:'not_qualified',champion:{theoryNumber:'L200-02'},categoryCheckMedians:Object.fromEntries(RESEARCH_GROUPS.map(([k],i)=>[k,70+i]))}]};historyMode=1;renderHistory();const rows=[...document.querySelectorAll('#lab-history tr')];const result={adopted:rows[0].classList.contains('lab-history-adopted'),normal:!rows[1].classList.contains('lab-history-adopted'),fill:[...rows[0].cells].every(x=>getComputedStyle(x).backgroundColor==='rgb(255, 246, 214)'),weights:rows.map(r=>[...r.cells].map(c=>getComputedStyle(c).fontWeight)),green:getComputedStyle(rows[0].cells[1]).color,normalColor:getComputedStyle(rows[1].cells[1]).color,otherColors:[...rows[0].cells].filter((_,i)=>i!==1).map(c=>getComputedStyle(c).color),values:rows.map(r=>[...r.cells].map(c=>c.textContent))};data=saved;historyMode=all;renderHistory();return result})()");
    assert.ok(emphasis.adopted&&emphasis.normal&&emphasis.fill);
    assert.deepEqual(await evaluate("Array.from(document.querySelectorAll('.lab-history-table thead th'),x=>x.textContent)"),["選出理論","採用判定","研究評価","判定評価","総合評価","継承中央値","進化中央値","探索中央値","所要時間"]);
    assert.deepEqual(emphasis.weights,Array.from({length:2},()=>['700','700',...Array(7).fill('400')]));
    assert.deepEqual(emphasis.values,[['L201-01','採用','90.00','80.00','80.00','60.25','61.25','62.25','14:05'],['L200-02','不採用',...Array(7).fill('―')]]);
    assert.ok(emphasis.otherColors.every(x=>x===emphasis.normalColor),'only adopted decision is red');
    assert.equal(emphasis.green,'rgb(179, 38, 30)');

    assert.ok(parentRaw.within&&parentRaw.plain,'coverage is plain text within system operation');
    const alignedTables="(()=>{const h=document.querySelector('.lab-history-table'),p=document.querySelector('.lab-parent-table'),widths=t=>[...t.tBodies[0].rows[0].cells].map(x=>x.getBoundingClientRect().width),fits=t=>t.parentElement.scrollWidth<=t.parentElement.clientWidth+1;const r=document.getElementById('lab-raw-racing');return {history:widths(h),parent:widths(p),fits:fits(h)&&fits(p)&&r.scrollWidth<=r.clientWidth+1}})()";
    const checkAligned=layout=>assert.ok(layout.history.length===9&&layout.parent.length===10&&layout.parent.every(w=>Math.abs(w-layout.parent.reduce((a,b)=>a+b,0)/layout.parent.length)<2),'parent and history tables must retain aligned column units');
    const desktopAligned=await evaluate(alignedTables);
    checkAligned(desktopAligned);
    assert.ok(desktopAligned.fits,'desktop aligned tables must fit');
    const tableFonts="(()=>{const cells=[...document.querySelectorAll('.lab-scroll table :is(th,td)')];const sizes=[...new Set(cells.map(x=>getComputedStyle(x).fontSize))];return sizes.length===1&&sizes[0]==='13px'&&[...document.querySelectorAll('.lab-parent-scores')].every(x=>getComputedStyle(x).fontSize==='11px')})()";
    assert.ok(await evaluate(tableFonts),'desktop table typography');
    assert.ok(await evaluate("(()=>{const h=document.querySelector('.site-header'),w=h.querySelector('.site-title-wrap'),t=w.querySelector('.site-title'),b=w.querySelector('.site-info-button'),hr=h.getBoundingClientRect(),tr=t.getBoundingClientRect(),br=b.getBoundingClientRect(),wr=w.getBoundingClientRect();return Math.abs((wr.left+wr.right)/2-(hr.left+hr.right)/2)<=1&&tr.right<=br.left+1&&br.right<=innerWidth+1&&getComputedStyle(t).textAlign==='center'&&Math.abs(br.width-32)<=1})()"),'original centered header layout');
    await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
    assert.ok(await evaluate("(()=>{const grid=document.querySelector('#lab-kpis'),tiles=[...grid.querySelectorAll('.lab-kpi')],rects=tiles.map(x=>x.getBoundingClientRect());return tiles.length===4&&rects.every(r=>Math.abs(r.top-rects[0].top)<1&&Math.abs(r.width-rects[0].width)<1)&&grid.scrollWidth<=grid.clientWidth+1&&rects[3].right<=innerWidth+1})()"),'mobile research KPI tiles must fit in one row of four equal columns');
    const mobileAligned=await evaluate(alignedTables);
    assert.ok(await evaluate(nestedPolicyCheck),'nested policy hierarchy remains indented on mobile');
    checkPrograms(await evaluate(programCheck));
    checkAligned(mobileAligned);
    assert.ok(!mobileAligned.fits,'mobile tables should scroll rather than compress');
    assert.ok(await evaluate(tableFonts),'mobile table typography');
    assert.ok(await evaluate("(()=>{const h=document.querySelector('.site-header'),w=h.querySelector('.site-title-wrap'),t=w.querySelector('.site-title'),b=w.querySelector('.site-info-button'),hr=h.getBoundingClientRect(),tr=t.getBoundingClientRect(),br=b.getBoundingClientRect(),wr=w.getBoundingClientRect();return Math.abs((wr.left+wr.right)/2-(hr.left+hr.right)/2)<=1&&tr.right<=br.left+1&&br.right<=innerWidth+1&&getComputedStyle(t).textAlign==='center'&&Math.abs(br.width-32)<=1})()"),'original centered header layout');
    assert.ok(await evaluate("(()=>{const cells=[...document.querySelectorAll('.lab-historical-table :is(th,td)')];return cells.length>0&&cells.every(c=>{const s=getComputedStyle(c);return s.fontSize==='13px'&&(s.textSizeAdjust||s.webkitTextSizeAdjust)==='100%'})})()"),'decision table must disable mobile text inflation');
    assert.ok(await evaluate("(()=>{const tables=[...document.querySelectorAll('.lab-scroll table')];return document.documentElement.scrollWidth<=innerWidth+1&&tables.every(t=>{const w=t.parentElement;if(w.scrollWidth<=w.clientWidth)return true;w.scrollLeft=100;const moved=w.scrollLeft>0;w.scrollLeft=0;return moved&&getComputedStyle(w).overflowX==='auto'})})()"),'all overflowing tables must be individually scrollable');
    assert.ok(await evaluate("(()=>{const a=document.querySelector('.lab-historical-table tbody td'),b=document.querySelector('.lab-history-table tbody td');return getComputedStyle(a).fontSize===getComputedStyle(b).fontSize&&!document.getElementById('lab-production-section');})()"),'mobile decision text size and retired section');
    await send('Emulation.setDeviceMetricsOverride',{width:1280,height:900,deviceScaleFactor:1,mobile:false});
    const stable=await evaluate("(()=>{const a=document.querySelector('#lab-candidates tr'),b=document.querySelector('#lab-history tr');render({...data,checkpointAt:new Date().toISOString()});return a===document.querySelector('#lab-candidates tr')&&b===document.querySelector('#lab-history tr');})()");
    assert.equal(stable,true,'unchanged research sections were replaced');
    const pausedState=await evaluate("(()=>{const previous=actionsStatus;actionsStatus=true;renderProgress({...data,state:'paused',maintenance:{paused:true}});paintResearchState({...data,state:'paused',maintenance:{paused:true}});const value=document.querySelector('#lab-kpis strong').textContent;actionsStatus=previous;renderProgress(data);return value;})()");
    assert.equal(pausedState,'停止中','maintenance hold must override active CI status');
    const progress=await evaluate("(()=>{const saved=actionsStatus;actionsStatus=true;const fixture={...data,state:'research',maintenance:{paused:false},round:999,roundTiming:null,years:[2022,2023],rounds:[{round:999,years:[],groupProgress:{'selection-evolve':[{done:8,total:16}],'selection-explore':[{done:12,total:16}],'index-evolve':[{done:0,total:16}],'index-explore':[{done:0,total:16}]}}]};renderProgress(fixture);const bar=document.getElementById('lab-rounds');const result={fill:bar.style.getPropertyValue('--round-progress'),children:bar.children.length,text:bar.textContent,role:bar.getAttribute('role'),production:!!document.getElementById('lab-production-progress'),color:getComputedStyle(bar,'::before').backgroundColor===getComputedStyle(document.querySelector('.lab-scroll th')).backgroundColor};actionsStatus=saved;renderProgress(data);return result})()");
    assert.deepEqual(progress,{fill:'37.5000%',children:0,text:'',role:'progressbar',production:false,color:true},'one continuous green bar without labels or dividers');
    const publishStatus=await evaluate("(()=>{const fixture={...data,checkpointAt:'2026-12-14T02:53:30Z',production:{events:[{event:'promote',eventId:'new',reason:{round:999}}],replay:{eventId:'old'}}};paintResearchState(fixture);const active=document.getElementById('lab-status').textContent;fixture.production.replay.eventId='new';paintResearchState(fixture);const done=document.getElementById('lab-status').textContent;paintResearchState(data);return {active,done}})()");
    assert.deepEqual(publishStatus,{active:'予想公開作業中・最終更新 2026/12/14 11:53:30',done:'最終更新 2026/12/14 11:53:30'});
    await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
    assert.ok(await evaluate("(()=>{const track=document.querySelector('.lab-progress-track'),bar=document.getElementById('lab-rounds');return track.scrollWidth<=track.clientWidth+1&&bar.getBoundingClientRect().right<=innerWidth&&bar.clientWidth>0&&bar.children.length===0})()"),'mobile progress fits the viewport');
    await send('Emulation.setDeviceMetricsOverride',{width:1280,height:900,deviceScaleFactor:1,mobile:false});
    const clock=await evaluate("(()=>{const previous=actionsStatus;actionsStatus=true;const now=Date.now(),fixture={...data,round:999,state:'research',maintenance:{paused:false},roundTiming:{round:999,startedAt:new Date(now-300000).toISOString(),averageSeconds:600,sampleCount:10},rounds:[{round:999}]};renderProgress(fixture);const bar=document.getElementById('lab-rounds'),fill=()=>bar.style.getPropertyValue('--round-progress');paintRoundTime(fixture,now);const halfway=fill(),note=document.getElementById('lab-round-time'),clockLeft=note.nextElementSibling===bar&&note.getBoundingClientRect().right<=bar.getBoundingClientRect().left&&Math.abs((note.getBoundingClientRect().top+note.getBoundingClientRect().bottom-bar.getBoundingClientRect().top-bar.getBoundingClientRect().bottom)/2)<1,clockLabel=note.textContent;paintRoundTime(fixture,now+1000);const advanced=parseFloat(fill())>50;paintRoundTime(fixture,now+900000);const capped=fill();paintRoundTime({...fixture,state:'paused'},now+1000000);const frozen=fill();paintRoundTime({...fixture,rounds:[{round:999,adoptionComplete:true}]},now+1000000);const complete=fill(),visible=!document.getElementById('lab-round-time').hidden;paintRoundTime({...fixture,round:1000,roundTiming:{...fixture.roundTiming,round:1000,startedAt:null}},now);const reset=fill();paintRoundTime({...fixture,roundTiming:null},now);const fallback=!bar.classList.contains('lab-time-progress');actionsStatus=previous;renderProgress(data);return {halfway,advanced,capped,frozen,complete,visible,reset,fallback,clockLeft,clockLabel}})()");
    assert.deepEqual(clock,{halfway:'50.0000%',advanced:true,capped:'99.0000%',frozen:'99.0000%',complete:'100.0000%',visible:true,reset:'0.0000%',fallback:true,clockLeft:true,clockLabel:'経過時間 5:00'},'time-based progress advances, caps, freezes, resets and falls back safely');
    assert.deepEqual(await evaluate("(()=>{const saved=actionsStatus;actionsStatus=true;const now=Date.now(),bar=document.getElementById('lab-rounds'),startedAt=new Date(now-600000).toISOString();const check=(round,basis,averageSeconds,sampleCount)=>{const f={...data,round,state:'research',maintenance:{paused:false},roundTiming:{round,startedAt,basis,averageSeconds,sampleCount},rounds:[{round}]};paintRoundTime(f,now);return [bar.style.getPropertyValue('--round-progress'),document.getElementById('lab-round-time').hidden]};const out=[check(201,'fixed',1200,0),check(210,'fixed',1200,0),check(211,'moving',800,10),check(212,'fallback',1200,9)];actionsStatus=saved;renderProgress(data);return out})()"),[['50.0000%',false],['50.0000%',false],['75.0000%',false],['50.0000%',false]],'R201–210 fixed estimate, R211 moving average and missing-evidence fallback');
    assert.deepEqual(await evaluate("(()=>{const saved=actionsStatus;actionsStatus=true;const now=Date.now(),fixture={...data,round:98765,state:'research',maintenance:{paused:false},roundTiming:{round:98765,startedAt:new Date(now-300000).toISOString(),averageSeconds:600,sampleCount:10},rounds:[{round:98765}]};paintRoundTime({...fixture,roundTiming:null},now);const bar=document.getElementById('lab-rounds');paintRoundTime(fixture,now);const initial=parseFloat(bar.style.getPropertyValue('--round-progress'))===50&&getComputedStyle(bar).transitionDuration==='0s'&&parseFloat(getComputedStyle(bar).getPropertyValue('--round-progress'))===50&&Math.abs(parseFloat(getComputedStyle(bar,'::before').width)-bar.clientWidth/2)<2;paintRoundTime(fixture,now+1000);const subsequent=bar.classList.contains('lab-time-animate')&&parseFloat(bar.style.getPropertyValue('--round-progress'))>50;paintRoundTime({...fixture,round:98766,roundTiming:{...fixture.roundTiming,round:98766,startedAt:new Date(now+1000).toISOString()}},now+1000);const reset=getComputedStyle(bar).transitionDuration==='0s'&&parseFloat(bar.style.getPropertyValue('--round-progress'))===0&&parseFloat(getComputedStyle(bar).getPropertyValue('--round-progress'))===0;actionsStatus=saved;renderProgress(data);return {initial,subsequent,reset}})()"),{initial:true,subsequent:true,reset:true},'first display and round changes jump directly to the correct fill; later ticks animate');
    assert.deepEqual(await evaluate("(()=>{const f={...data,round:999,roundTiming:null,rounds:[{round:999,complete:true,adoptionComplete:false}]};renderProgress(f);const bar=document.getElementById('lab-rounds'),pending=bar.style.getPropertyValue('--round-progress');f.rounds[0].adoptionComplete=true;renderProgress(f);const complete=bar.style.getPropertyValue('--round-progress');renderProgress(data);return {pending,complete}})()"),{pending:'83.3333%',complete:'100.0000%'},'fallback never completes before adoption decision');
    const decisionStyles=await evaluate("(()=>{renderAdoption({...data,shadow:{historical:{incumbentResearchScore:80,researchScore:90,incumbentCheckScore:90,checkScore:80,checks:{researchImprovement:true,checkImprovement:false}}}});const table=document.querySelector('#lab-adoption-historical table'),headers=[...table.tHead.rows[0].cells].map(c=>c.textContent),rows=[...table.tBodies[0].rows];const result=rows.map((r,i)=>{const cell=label=>r.cells[headers.indexOf(label)],score=cell('選出'),decision=cell('判定'),base=cell('採用'),expected=i===0?'lab-up':'lab-down';return {weights:[score,decision,base].map(c=>Number(getComputedStyle(c).fontWeight)),resultColor:getComputedStyle(score).color,decisionColor:getComputedStyle(decision).color,correctClass:score.classList.contains(expected)&&decision.classList.contains(expected)&&!base.classList.contains('lab-up')&&!base.classList.contains('lab-down'),values:[decision.textContent,score.textContent,base.textContent]}});renderAdoption(data);return result;})()");
    assert.equal(decisionStyles.length,2);
    assert.deepEqual(await evaluate("([[80,95],[50,110],[49.9,110],[50,110.1],[31,126],[90,90]].map(v=>distributionScale(v)))"),[
        {min:50,max:110,ticks:[50,60,70,80,90,100,110]},
        {min:50,max:110,ticks:[50,60,70,80,90,100,110]},
        {min:40,max:110,ticks:[40,50,60,70,80,90,100,110]},
        {min:50,max:120,ticks:[50,60,70,80,90,100,110,120]},
        {min:30,max:130,ticks:[30,40,50,60,70,80,90,100,110,120,130]},
        {min:50,max:110,ticks:[50,60,70,80,90,100,110]}
    ],'dot plots retain the standard 50–110 range and extend only for outliers');
    const distribution=await evaluate("(()=>{const candidates=RESEARCH_GROUPS.flatMap(([category],g)=>Array.from({length:24},(_,i)=>({id:g+'-'+i,theoryNumber:'L1-'+(g*24+i+1),category,score:100+i,yearly:{2025:{winStake:100,triStake:200,winROI:60+i,triROI:80+i}}})));const fixture={...data,comparison:{...data.comparison,candidates,champion:candidates[0],validationYears:[2025],adopted:{yearly:{2025:{winStake:100,triStake:100,winROI:99,triROI:99}}}},shadow:{id:candidates[0].id,historical:{incumbentCheckScore:75}}};renderAdoption(fixture);const host=document.getElementById('lab-validation-distribution'),svg=host.querySelector('svg');const points=[...svg.querySelectorAll('circle[fill-opacity]')],rings=[...svg.querySelectorAll('circle[fill=none]')],ref=svg.querySelector('line[stroke-dasharray]');const result={points:points.length,colors:[...new Set(points.map(p=>p.getAttribute('fill')))],ring:rings.length===1&&rings[0].getAttribute('cx')===points[0].getAttribute('cx')&&rings[0].getAttribute('cy')===points[0].getAttribute('cy'),reference:!!ref&&Math.abs(Number(ref.getAttribute('x1'))-(Number(points[0].getAttribute('cx'))+5*(Number(points[23].getAttribute('cx'))-Number(points[0].getAttribute('cx')))/23))<0.01,tooltips:document.querySelectorAll('[title],svg title').length,above:host.nextElementSibling.querySelector('.lab-historical-table')!==null};renderAdoption(data);return result})()");
    assert.ok(await evaluate("(()=>{const group=RESEARCH_GROUPS[0];const groups=RESEARCH_GROUPS.map(([key,label,color])=>({key,label,color,plotted:[{id:key,score:90}],median:90}));const result=['research','validation'].every(metric=>{renderCategoryDistribution(data,groups,metric);const host=document.getElementById(metric==='research'?'lab-category-distribution':'lab-validation-distribution'),labels=[...host.querySelectorAll('svg text[text-anchor=end]')].filter(x=>RESEARCH_GROUPS.some(g=>g[1]===x.textContent));return labels.length===4&&labels.every(x=>x.getBBox().x>=3)&&Math.min(...labels.map(x=>x.getBBox().x))<=5.1&&labels.every(x=>Number(x.getAttribute('x'))===Number(labels[0].getAttribute('x')))});renderCategoryResults(data);renderAdoption(data);return result})()"),'category labels use only necessary left margin');
    assert.deepEqual(distribution,{points:96,colors:['#218477','#465CB5','#A34E85','#B58A24'],ring:true,reference:true,tooltips:0,above:true});
    assert.deepEqual(await evaluate("(()=>{const group=RESEARCH_GROUPS[0],groups=[{key:group[0],label:group[1],color:group[2],plotted:[{id:'legend-fixture',score:90}],median:90}];renderCategoryDistribution(data,groups,'research');renderCategoryDistribution(data,groups,'validation');const labels=['lab-category-distribution','lab-validation-distribution'].map(id=>document.getElementById(id).querySelector('.lab-chart-legend').firstElementChild.textContent);renderCategoryResults(data);renderAdoption(data);return labels})()"),['値は研究評価','値は判定評価'],'point charts label their values first in the legend');
    assert.deepEqual(await evaluate("(()=>{const saved=adoptionMetric;adoptionMetric='validation';const candidates=RESEARCH_GROUPS.map(([category],i)=>({id:'toggle-'+i,theoryNumber:'L1-'+(i+1),category,score:100,yearly:{2024:{winStake:300,triStake:300,winROI:100+i,triROI:100+i},2025:{winStake:100,triStake:100,winROI:60+i,triROI:60+i}},totalScore:90+i}));const fixture={...data,comparison:{...data.comparison,candidates,champion:candidates[0],baseline:{2024:{},2025:{}},validationYears:[2025]},shadow:{id:candidates[0].id,historical:{incumbentCheckScore:65,incumbentScore:95,checks:{researchImprovement:true,checkImprovement:false}}}};renderAdoption(fixture);const host=()=>document.getElementById('lab-validation-distribution'),button=()=>host().querySelector('.lab-distribution-toggle'),snapshot=()=>({label:button().textContent,point:Number(host().querySelector('circle[fill-opacity]').getAttribute('cx')),ref:Number(host().querySelector('line[stroke-dasharray]').getAttribute('x1')),table:document.querySelector('.lab-historical-table').textContent});const initial=snapshot();button().click();const overall=snapshot();renderAdoption(fixture);const persisted=snapshot();button().click();const back=snapshot();const ok={labels:[initial.label,overall.label,back.label],points:overall.point>initial.point,reference:overall.ref>initial.ref,table:initial.table===overall.table&&overall.table===back.table,persisted:persisted.label===overall.label&&persisted.point===overall.point,reversible:initial.point===back.point&&initial.ref===back.ref,focus:document.activeElement===button()};adoptionMetric=saved;renderAdoption(data);return ok})()"),{labels:['値は判定評価','値は総合評価','値は判定評価'],points:true,reference:true,table:true,persisted:true,reversible:true,focus:true},'adoption plot toggles metric, incumbent and points without changing gate or losing state');
    assert.deepEqual(decisionStyles.map(r=>r.values),[['合格','90.00','80.00'],['不合格','80.00','90.00']]);
    assert.ok(decisionStyles.every(r=>r.weights.every(w=>w>=700)&&r.resultColor===r.decisionColor&&r.correctClass),'adoption score styling');
    assert.deepEqual(decisionStyles.map(r=>r.resultColor),['rgb(179, 38, 30)','rgb(24, 32, 28)'],'successful comparisons red, unsuccessful comparisons black');
    assert.deepEqual(errors,[],'uncaught browser errors');
    console.log('BROWSER PERFORMANCE',JSON.stringify({desktopFirstTableMs:Math.round(first),desktopCatalogueMs:Math.round(complete),mobileFirstTableMs:Math.round(mobile),initialRequests:initial.length,desktopTableWidth:desktop,monthRequests:shards,initialRaceListBytes:initialBytes,annualSummariesVerified:actualYears.length,sameMonthReuseVerified:Boolean(secondDay),differentMonthVerified:Boolean(otherMonth),keyboardVerified:Boolean(secondDay||otherMonth),recentOutageRecoveryVerified:true,unchangedResearchSections:true,desktopMobileParity:true}));
  }finally{
    socket?.close();child.kill();
    server.close();
    await sleep(200);
    fs.rmSync(profile,{recursive:true,force:true,maxRetries:3});
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
