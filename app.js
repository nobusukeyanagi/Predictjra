function horseBox(no, race, extraClass = '') {
  const count = Number(effectiveHorseCount(race));
  const derived = frameNumber(no, count);
  const saved = race?.horseFrames?.[String(no)] ?? race?.horseFrames?.[no];
  const savedFrame = Number(saved);
  // For a normal JRA card the frame is deterministic from horse number + field size.
  // Prefer that value over a contradictory scraped value.  Stored data is used only
  // for legacy rows that do not have a usable horseCount.
  const hasReliableCount = Number.isInteger(count) && count >= Number(no) && count <= 18;
  const frame = hasReliableCount
    ? derived
    : (Number.isInteger(savedFrame) && savedFrame >= 1 && savedFrame <= 8 ? savedFrame : derived);
  const classes = [`horse-box`, `frame-${frame}`, extraClass].filter(Boolean).join(' ');
  return `<span class="${classes}" title="馬番 ${escapeHtml(no)} / ${frame}枠">${escapeHtml(no)}</span>`;
}

function predictionBoxes(numbers, race) {
  return `<div class="horses">${numbers.map(n => horseBox(n, race)).join('')}</div>`;
}

function resultRoleClass(no, race, prediction) {
  if (isDebutRace(race)) return '';
  const horseNo = Number(no);
  const main = Number(prediction?.axes?.[0]);
  const second = Number(prediction?.axes?.[1]);
  const danger = new Set([
    ...(Array.isArray(race?.danger) ? race.danger : []),
    ...(Array.isArray(race?.prediction?.excluded) ? race.prediction.excluded : []),
    ...(Array.isArray(prediction?.excluded) ? prediction.excluded : [])
  ].map(Number));
  if (horseNo === main) return 'result-role-main';
  if (horseNo === second) return 'result-role-second';
  if (danger.has(horseNo)) return 'result-role-danger';
  return '';
}

function resultBoxes(result, race, prediction) {
  const box = no => horseBox(no, race, resultRoleClass(no, race, prediction));
  const trifectas = Array.isArray(result?.trifectas)
    ? result.trifectas.filter(item => Array.isArray(item?.horses) && item.horses.length === 3)
    : [];

  if (trifectas.length) {
    return `<div class="trifecta-result-stack">${trifectas.map(item =>
      `<div class="trifecta-result-line">${item.horses.map(no => box(Number(no))).join('<span class="place-sep">&gt;</span>')}</div>`
    ).join('')}</div>`;
  }

  if (!result?.places?.length) return '<span class="place-sep">—</span>';
  const groups = result.places.map(group => {
    if (group.length === 1) return box(group[0]);
    return `<span class="horses">${group.map(n => box(n)).join('<span class="place-sep">=</span>')}</span>`;
  });
  return `<div class="horses">${groups.join('<span class="place-sep">›</span>')}</div>`;
}

function judgement(race, prediction) {
  if (isDebutRace(race)) return '';
  if (!predictionSettled(race)) return '<span class="judgement pending">未確定</span>';
  return anyPredictionHit(race, prediction)
    ? '<span class="judgement hit">的中</span>'
    : '';
}

function dateLabel(iso) {
  const d = new Date(`${iso}T00:00:00+09:00`);
  const weekdays = ['日','月','火','水','木','金','土'];
  return `${iso}（${weekdays[d.getDay()]}）`;
}

function actualPayoutAmounts(items) {
  if (!Array.isArray(items) || !items.length) return ['—'];
  return items.map(item => yen(Number(item?.payout || 0)));
}

function payoutAmountMarkup(items, rateText = '') {
  const amounts = actualPayoutAmounts(items);
  if (amounts.length <= 1) {
    return `<span class="payout-amount payout-line">${amounts[0]}</span>${rateText ? `<span class="payout-rate">${rateText}</span>` : ''}`;
  }
  const second = amounts.slice(1).join(' / ');
  return `<span class="payout-amount payout-line">${amounts[0]}</span><span class="payout-amount payout-line">${second}${rateText ? `<span class="payout-rate payout-rate-inline">${rateText}</span>` : ''}</span>`;
}

function winPayoutMarkup(items) {
  const rows = Array.isArray(items) ? items : [];
  if (rows.length <= 1) return payoutAmountMarkup(rows);
  return `<div class="win-payout-stack">${rows.map(item =>
    `<div class="win-payout-row"><span class="payout-amount">${yen(Number(item?.payout || 0))}</span></div>`
  ).join('')}</div>`;
}

function trifectaPayoutMarkup(items, rateText = '') {
  const rows = Array.isArray(items) ? items : [];
  if (rows.length <= 1) return payoutAmountMarkup(rows, rateText);
  return `<div class="trifecta-payout-stack">${rows.map((item, index) =>
    `<div class="trifecta-payout-row"><span class="payout-amount">${yen(Number(item?.payout || 0))}</span>${index === rows.length - 1 && rateText ? `<span class="payout-rate payout-rate-inline">${rateText}</span>` : ''}</div>`
  ).join('')}</div>`;
}

function raceGrade(race) {
  if(hasDebutClass(race))return '新';
  if(['新','未','1勝','2勝','3勝','OP','L','GI','GII','GIII','JGI','JGII','JGIII'].includes(race?.raceGrade))return race.raceGrade;
  const detail=race?.modelMeta?.indexDetail;
  const text=[race?.raceGrade,race?.grade,race?.classHint,race?.raceClass,race?.raceName,detail?.title,detail?.raceConditions?.raceClass,detail?.raceConditions?.grade].filter(Boolean).join(' ').normalize('NFKC').toUpperCase();
  const graded=text.match(/(?:J[・.\s-]*)?G(?:III|II|I|[123])(?![I123A-Z])/);
  if(graded){
    const token=graded[0].replace(/[・.\s-]/g,'');
    return token.replace(/3$/,'III').replace(/2$/,'II').replace(/1$/,'I');
  }
  if(/リステッド|\(L\)|(?:^|\s)L(?:\s|$)/.test(text))return 'L';
  if(/新馬/.test(text)||race?.predictionDisabledReason==='新馬戦')return '新';
  if(/未勝利/.test(text))return '未';
  const wins=text.match(/([123])勝/);
  if(wins)return wins[1]+'勝';
  if(/オープン|(?:^|[^A-Z])OP(?:[^A-Z]|$)/.test(text))return 'OP';
  return '—';
}

function escapeHtml(value){
  return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function raceNameCell(race) {
  return `<span class="venue">${escapeHtml(race.venue)}</span> ${escapeHtml(race.raceNo)}R`;
}

function payoutCellClass({ debut, settled, hit }) {
  if (debut) return 'payout-miss';
  if (!settled) return 'payout-neutral';
  return hit ? 'payout-hit' : 'payout-miss';
}

function renderYearSummary(year, summary, expanded) {
  const ready=Boolean(summary);
  summary=summary||{};
  return `<section class="day-card overall-card year-heading" aria-label="${escapeHtml(year)}年の成績">
    <div class="day-top overall-top">
      <div class="date-wrap"><span class="date-label">${escapeHtml(year)}年</span></div>
      <div class="day-summary">
        <div class="summary-item"><span class="summary-label">的中数</span><span class="summary-value">${ready ? escapeHtml(summary.hits)+' / '+escapeHtml(summary.finishedCount) : '—'}</span></div>
        <div class="summary-item"><span class="summary-label">単回収率</span><span class="summary-value${summary.winRecovery > 100 ? ' summary-profit' : ''}">${ready ? percent(summary.winRecovery) : '—'}</span></div>
        <div class="summary-item"><span class="summary-label">三回収率</span><span class="summary-value${summary.triRecovery > 100 ? ' summary-profit' : ''}">${ready ? percent(summary.triRecovery) : '—'}</span></div>
      </div>
      <button class="day-toggle year-toggle" type="button" aria-controls="year-days-${escapeHtml(year)}" aria-label="${escapeHtml(year)}年を${expanded ? '折りたたむ' : '開く'}" aria-expanded="${expanded}"><span class="day-toggle-icon" aria-hidden="true"></span></button>
    </div>
  </section>`;
}

const YEAR_GROUPS = new Map();
const LOADED_YEAR_DAYS = new Map();
const DAY_BY_DATE = new Map();
const ARCHIVE_LOADED_FILES = new Map();
const DAY_METADATA = new Map();
const MONTH_REQUESTS = new Map();
const ARCHIVE_ROOT = './data/history_years/';
const LIST_ROOT = './data/race_lists/';
const yieldToPage = () => new Promise(resolve => setTimeout(resolve, 0));

function renderYearGroup(year, summary, expanded, days = null) {
  const rows = days ? days.map((day, i) => renderDay(day, expanded && i < 2)).join('') : '';
  return `<section class="year-group${expanded ? '' : ' year-collapsed'}" data-year="${escapeHtml(year)}">
    ${renderYearSummary(year, summary, expanded)}
    <div class="year-days" id="year-days-${escapeHtml(year)}"${expanded ? '' : ' hidden'}>${rows}</div>
  </section>`;
}
function registerYearDays(year, days, merge = false) {
  const byDate = new Map((merge ? LOADED_YEAR_DAYS.get(year) || [] : []).map(d => [d.date,d]));
  for(const day of days){
    if(!day.races?.length)continue;
    day.races.forEach(race => syncRaceDetailFromData(race, day.date));
    byDate.set(day.date,day);
    DAY_BY_DATE.set(day.date,day);
  }
  const sorted = [...byDate.values()].sort((a,b) => b.date.localeCompare(a.date));
  LOADED_YEAR_DAYS.set(year, sorted);
  return sorted;
}
async function fetchList(compactPath,originalPath,query){
  try{
    const res=await fetchWithRetry(compactPath+query,{cache:'no-cache'});
    if(res.ok){const data=await res.json();if(Array.isArray(data.days))return data;}
  }catch(error){console.warn('Compact race list unavailable:',error);}
  const res=await fetchWithRetry(originalPath+query,{cache:'no-cache'});
  if(!res.ok)throw Error('HTTP '+res.status);
  return res.json();
}
async function appendDayCards(panel, days){
  // Insert collapsed cards in small batches, leaving opportunities for paint and input.
  const existing=new Set([...panel.querySelectorAll('[data-day-date]')].map(card=>card.dataset.dayDate));
  const pending=days.filter(day=>!existing.has(day.date));
  for(let i=0;i<pending.length;i+=12){
    panel.insertAdjacentHTML('beforeend',pending.slice(i,i+12).map(day=>renderDay(day,false)).join(''));
    if(i+12<pending.length)await yieldToPage();
  }
}
async function loadYearArchive(year, panel) {
  if(panel.dataset.ready==='true'||panel.dataset.loading==='true')return;
  panel.dataset.loading='true';
  panel.querySelector('.archive-load-message')?.remove();
  const message=document.createElement('p');
  message.className='loading archive-load-message';
  message.textContent='過去のレースデータを読み込んでいます…';
  panel.append(message);
  try {
    const entry=YEAR_GROUPS.get(year);
    if(entry?.catalogueDays){
      await appendDayCards(panel,entry.catalogueDays);
    }else if(entry?.days){
      await appendDayCards(panel,entry.days);
    }else{
      if(!entry||!Array.isArray(entry.files)||!entry.files.length)throw Error('Missing year files');
      const files=[...new Set(entry.files)].sort((a,b)=>b.localeCompare(a));
      if(files.some(file=>!/^\d{4}-\d{2}\.json$/.test(file)||!file.startsWith(year+'-')))throw Error('Invalid history filename');
      const completed=ARCHIVE_LOADED_FILES.get(year)||new Set();
      ARCHIVE_LOADED_FILES.set(year,completed);
      for(const file of files){
        if(completed.has(file))continue;
        const part=await fetchList(LIST_ROOT+file,ARCHIVE_ROOT+file,'?v='+encodeURIComponent(entry.version));
        if(!Array.isArray(part.days))throw Error('Invalid archive days');
        registerYearDays(year,part.days,true);
        message.remove();
        await appendDayCards(panel,part.days.filter(d=>d.races?.length).sort((a,b)=>b.date.localeCompare(a.date)));
        completed.add(file);
        panel.append(message);
        await yieldToPage();
      }
    }
    panel.dataset.ready='true';
    message.remove();
  } catch(error){
    console.error(error);
    message.className='error archive-load-message';
    message.textContent='過去年の読み込みに失敗しました。閉じて開き直すと再取得します。';
    if(!message.isConnected)panel.append(message);
  } finally {delete panel.dataset.loading;}
}
function renderRaceTable(day) {
  const races = [...day.races].sort((a,b) => (VENUE_ORDER[a.venue] ?? 99) - (VENUE_ORDER[b.venue] ?? 99) || a.raceNo - b.raceNo);
  const rows = races.map(r => {
    const debut = isDebutRace(r);
    const prediction = effectivePrediction(r);
    const settled = debut
      ? Array.isArray(r?.result?.places) && r.result.places.length > 0
      : predictionSettled(r);
    const winHit = !debut && settled && mainHorseWon(r, prediction);
    const triHit = !debut && settled && trifectaHit(r);
    const anyHit = winHit || triHit;
    const triRate = !debut && settled
      ? (trifectaReturn(r, prediction) / (600 * prediction.opponents.length) * 100)
      : null;
    const rowClassBase = anyHit ? 'hit-row' : (debut ? 'debut-row' : (settled ? 'miss-row' : ''));
    const winItems = r?.result?.winPayouts || [];
    const singleMarkup = winPayoutMarkup(winItems);
    const trifectaItems = r?.result?.trifectas || [];
    const triMarkup = trifectaPayoutMarkup(
      trifectaItems,
      triHit && triRate != null ? percent(triRate) : ''
    );
    const multiWin = Array.isArray(winItems) && winItems.length > 1;
    const multiTrifecta = Array.isArray(trifectaItems) && trifectaItems.length > 1;
    const rowClass = `${rowClassBase}${multiWin || multiTrifecta ? ' multi-payout-row' : ''}${multiTrifecta ? ' multi-trifecta-row' : ''}`.trim();
    const mainCell = debut ? '<span class="no-prediction-dash">—</span>' : predictionBoxes(prediction.axes?.slice(0,1) || [], r);
    const secondCell = debut ? '<span class="no-prediction-dash">—</span>' : predictionBoxes(prediction.axes?.slice(1,2) || [], r);
    const opponentCell = debut ? '<span class="no-prediction-label">予想対象外</span>' : predictionBoxes(prediction.opponents || [], r);
    return `<tr class="${rowClass}">
      <td class="race-name">${raceNameCell(r)}</td>
      <td class="race-grade">${raceGrade(r)}</td>
      <td>${mainCell}</td>
      <td>${secondCell}</td>
      <td>${opponentCell}</td>
      <td class="result-cell">${resultBoxes(r.result, r, prediction)}</td>
      <td>${judgement(r, prediction)}</td>
      <td class="money payout-cell ${payoutCellClass({ debut, settled, hit: winHit })}">${singleMarkup}</td>
      <td class="money payout-cell trifecta-cell ${payoutCellClass({ debut, settled, hit: triHit })}">${triMarkup}</td>
    </tr>`;
  }).join('');

  return `      <div class="table-scroll">
        <table class="race-table">
          <thead>
            <tr class="column-row"><th>レース</th><th>クラス</th><th>本命</th><th>対抗</th><th>相手</th><th>結果</th><th>判定</th><th>単勝</th><th>三連単</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
}

function renderDay(day, initiallyExpanded = true) {
  const summary=day.summary||daySummary(day);
  const dl=dateLabel(day.date);
  const collapsedClass = initiallyExpanded ? '' : ' is-collapsed';
  return `<section class="day-card${collapsedClass}" data-day-date="${escapeHtml(day.date)}">
    <div class="day-top">
      <div class="date-wrap"><span class="date-label">${escapeHtml(dl)}</span></div>
      <div class="day-summary">
        <div class="summary-item"><span class="summary-label">的中数</span><span class="summary-value">${escapeHtml(summary.hits)} / ${escapeHtml(summary.predictedCount)}</span></div>
        <div class="summary-item"><span class="summary-label">単回収率</span><span class="summary-value${summary.winRecovery > 100 ? ' summary-profit' : ''}">${percent(summary.winRecovery)}</span></div>
        <div class="summary-item"><span class="summary-label">三回収率</span><span class="summary-value${summary.triRecovery > 100 ? ' summary-profit' : ''}">${percent(summary.triRecovery)}</span></div>
      </div>
      <button class="day-toggle" type="button" aria-label="${initiallyExpanded ? 'この日付を折りたたむ' : 'この日付を開く'}" aria-expanded="${initiallyExpanded ? 'true' : 'false'}">
        <span class="day-toggle-icon" aria-hidden="true"></span>
      </button>
    </div>
    <div class="day-content">
      ${initiallyExpanded ? renderRaceTable(day) : ''}
    </div>
  </section>`;
}

function bindDayToggles() {
  document.addEventListener('click', event => {
    const toggle = event.target instanceof Element ? event.target.closest('.day-toggle') : null;
    if (!toggle) return;

    if (toggle.classList.contains('year-toggle')) {
      const group = toggle.closest('.year-group');
      const panel = group?.querySelector('.year-days');
      if (!group || !panel) return;
      const collapsed = group.classList.toggle('year-collapsed');
      const year = group.dataset.year;
      panel.hidden = collapsed;
      toggle.setAttribute('aria-expanded', String(!collapsed));
      toggle.setAttribute('aria-label', year + '年を' + (collapsed ? '開く' : '折りたたむ'));
      if (!collapsed) loadYearArchive(year, panel);
        return;
    }
    const card = toggle.closest('.day-card');
    if (!card) return;

    const collapsed = card.classList.toggle('is-collapsed');
    if(!collapsed){
      openDayCard(card);
    }
    toggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    toggle.setAttribute('aria-label', collapsed ? 'この日付を開く' : 'この日付を折りたたむ');
  });
}

/*
 * SPで横方向に「引っ張る」操作が端を越えないようにする。
 * - 表の途中では通常どおり横スクロール可能
 * - 左端/右端では、それ以上外側へのドラッグを抑止
 * - 表以外では横方向のドラッグを抑止
 * - 縦スクロールは維持
 */
function lockHorizontalPull() {
  let startX = 0;
  let startY = 0;
  let startScrollLeft = 0;
  let scroller = null;

  const clampScrollLeft = element => {
    if (!(element instanceof Element)) return;
    if (!element.matches('.table-scroll')) return;
    const maxScrollLeft = Math.max(0, element.scrollWidth - element.clientWidth);
    if (element.scrollLeft < 0) element.scrollLeft = 0;
    if (element.scrollLeft > maxScrollLeft) element.scrollLeft = maxScrollLeft;
  };

  document.addEventListener('touchstart', event => {
    if (event.touches.length !== 1) return;
    const touch = event.touches[0];
    startX = touch.clientX;
    startY = touch.clientY;
    scroller = event.target instanceof Element
      ? event.target.closest('.table-scroll')
      : null;
    startScrollLeft = scroller?.scrollLeft || 0;
    if (scroller) clampScrollLeft(scroller);
  }, { passive: true });

  document.addEventListener('touchmove', event => {
    if (event.touches.length !== 1) return;

    const touch = event.touches[0];
    const dx = touch.clientX - startX;
    const dy = touch.clientY - startY;

    if (Math.abs(dx) <= Math.abs(dy)) return;

    if (!scroller) {
      event.preventDefault();
      return;
    }

    const maxScrollLeft = Math.max(0, scroller.scrollWidth - scroller.clientWidth);
    const requestedScrollLeft = startScrollLeft - dx;

    if (requestedScrollLeft <= 0) {
      scroller.scrollLeft = 0;
      event.preventDefault();
      return;
    }

    if (requestedScrollLeft >= maxScrollLeft) {
      scroller.scrollLeft = maxScrollLeft;
      event.preventDefault();
    }
  }, { passive: false });

  document.addEventListener('touchend', () => {
    if (scroller) clampScrollLeft(scroller);
    scroller = null;
  }, { passive: true });

  document.addEventListener('touchcancel', () => {
    if (scroller) clampScrollLeft(scroller);
    scroller = null;
  }, { passive: true });

  // Safari can temporarily report negative / over-max scrollLeft while rubber-banding.
  // Clamp it immediately so the blank gutter is never exposed.
  document.addEventListener('scroll', event => {
    clampScrollLeft(event.target);
  }, true);
}

async function archiveIndex(){
  try{
    const res=await fetchWithRetry(ARCHIVE_ROOT+'index.json',{cache:'no-cache'});
    if(res.ok)return (await res.json()).years||[];
    if(res.status!==404)console.warn('Historical index unavailable:',res.status);
  }catch(error){console.warn('Historical archive unavailable:',error);}
  return [];
}
function insertYearGroup(app,year,markup){
  const next=[...app.querySelectorAll('.year-group')].find(group=>group.dataset.year<year);
  if(next)next.insertAdjacentHTML('beforebegin',markup);else app.insertAdjacentHTML('beforeend',markup);
}
function showReplayNote(app,data){
  app.querySelector('.index-theory-note')?.remove();
  if(!data.productionReplay)return;
  const note=document.createElement('p');note.className='index-theory-note';
  note.textContent='表示理論 '+data.productionReplay.theoryNumber+' ｜ 過去成績は現行理論による再計算値（当時の公開予想とは異なります）'+(data.productionReplay.pending?' ｜ 新理論反映準備中':'');
  app.prepend(note);
}
async function recentSnapshot(){
  try{
    const response=await fetch(LIST_ROOT+'recent.json',{cache:'no-cache',signal:AbortSignal.timeout(5000)});
    if(!response.ok)return null;
    const d=await response.json();
    return typeof d.snapshot==='string'&&Array.isArray(d.days)&&d.days.length&&d.days.every(day=>day.races?.length)?d:null;
  }catch(error){return null;}
}
async function fetchWithRetry(url,options={},attempts=2){
  for(let i=0;i<attempts;i++){
    try{
      const response=await fetch(url,{...options,signal:AbortSignal.timeout(10000)});
      if(response.status<500&&response.status!==429||i===attempts-1)return response;
    }catch(error){if(i===attempts-1)throw error;}
    await new Promise(resolve=>setTimeout(resolve,350*(i+1)));
  }
}
const RECOVERY_KEY='predictjra-recover-date';
async function recoverMissingMonth(file,date){
  const latest=await readCatalogue();
  const entry=latest?.years.flatMap(y=>y.days).find(d=>d.date===date);
  if(!entry||entry.file===file)return false;
  // Never combine two publication snapshots. Restore the selected date on reload.
  try{
    if(sessionStorage.getItem(RECOVERY_KEY)===date)return false;
    sessionStorage.setItem(RECOVERY_KEY,date);
  }catch(error){return false;}
  location.reload();
  return true;
}
async function restoreRecoveredDate(){
  let date;
  try{date=sessionStorage.getItem(RECOVERY_KEY);}catch(error){return;}
  if(!date)return;
  const year=date.slice(0,4),group=document.querySelector('.year-group[data-year="'+year+'"]');
  if(group){
    const panel=group.querySelector('.year-days');
    if(group.classList.contains('year-collapsed')){
      group.classList.remove('year-collapsed');
      panel.hidden=false;
      const toggle=group.querySelector('.year-toggle');
      toggle.setAttribute('aria-expanded','true');
      toggle.setAttribute('aria-label',year+'年を折りたたむ');
    }
    if(panel)await loadYearArchive(year,panel);
    const card=panel?.querySelector('[data-day-date="'+date+'"]');
    if(card?.classList.contains('is-collapsed'))card.querySelector('.day-toggle').click();
    card?.scrollIntoView({block:'start'});
  }
  try{sessionStorage.removeItem(RECOVERY_KEY);}catch(error){}
}
async function fetchMonth(file){
  if(!/^shards\/\d{4}-\d{2}-[a-f0-9]{24}\.json$/.test(file))throw Error('Invalid month filename');
  if(MONTH_REQUESTS.has(file))return MONTH_REQUESTS.get(file);
  const task=(async()=>{
    const res=await fetchWithRetry(LIST_ROOT+file,{cache:'force-cache'});
    if(!res.ok){const error=Error('HTTP '+res.status);error.status=res.status;throw error;}
    const d=await res.json();
    if(!Array.isArray(d.days)||d.days.some(day=>day.date.slice(0,7)!==file.slice(7,14)||!Array.isArray(day.races)))throw Error('Invalid month');
    return d.days;
  })();
  MONTH_REQUESTS.set(file,task);
  try{return await task;}catch(error){MONTH_REQUESTS.delete(file);throw error;}
}
async function openDayCard(card){
  const content=card.querySelector('.day-content'),date=card.dataset.dayDate;
  if(!content||content.querySelector('.race-table')||content.dataset.loading==='true')return;
  let day=DAY_BY_DATE.get(date);
  if(day){content.innerHTML=renderRaceTable(day);return;}
  const meta=DAY_METADATA.get(date);
  if(!meta)return;
  content.dataset.loading='true';
  content.innerHTML='<p class="loading">レースデータを読み込んでいます…</p>';
  try{
    const days=await fetchMonth(meta.file);
    registerYearDays(date.slice(0,4),days,true);
    day=DAY_BY_DATE.get(date);
    if(!day)throw Error('Missing race day');
    content.innerHTML=card.classList.contains('is-collapsed')?'':renderRaceTable(day);
  }catch(error){
    console.error(error);
    if(error.status===404&&await recoverMissingMonth(meta.file,date))return;
    content.innerHTML='<p class="error">読み込みに失敗しました。閉じて開き直すと再取得します。</p>';
  }finally{delete content.dataset.loading;}
}
async function readCatalogue(){
  try{
    const res=await fetch(LIST_ROOT+'catalogue.json',{cache:'no-cache',signal:AbortSignal.timeout(8000)});
    if(!res.ok)return null;
    const d=await res.json();
    if(![1,2].includes(d.version)||typeof d.snapshot!=='string'||!Array.isArray(d.years))return null;
    if(d.version===1&&!Array.isArray(d.recent))return null;
    if(d.version===2&&(!Array.isArray(d.recentDates)||d.recentDates.length>2||d.recentDates.some(date=>typeof date!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(date))))return null;
    if(d.years.some(y=>!/^\d{4}$/.test(String(y.year))||!y.summary||!Array.isArray(y.days)||y.days.some(day=>!day.summary||!day.date.startsWith(y.year+'-')||!/^shards\/\d{4}-\d{2}-[a-f0-9]{24}\.json$/.test(day.file))))return null;
    return d;
  }catch(error){console.warn('Race catalogue unavailable:',error);return null;}
}
function matchingRecent(preview,catalogue){
  const dates=catalogue.version===2?catalogue.recentDates:catalogue.recent.map(day=>day.date);
  return Boolean(preview&&preview.snapshot===catalogue.snapshot&&preview.days.length===dates.length&&preview.days.every((day,i)=>day.date===dates[i]));
}
async function resolveCatalogueRecent(d,preview){
  if(d.version===1)return d.recent;
  if(matchingRecent(preview,d))return preview.days;
  // If deployment changes during initial requests, use only the catalogue's
  // content-addressed shards. Never mix an outdated preview with new totals.
  const meta=new Map(d.years.flatMap(y=>y.days).map(day=>[day.date,day]));
  const files=new Map();
  return Promise.all(d.recentDates.map(async date=>{
    const file=meta.get(date)?.file;
    if(!file)throw Error('Missing recent date metadata: '+date);
    if(!files.has(file))files.set(file,fetchMonth(file));
    const day=(await files.get(file)).find(day=>day.date===date);
    if(!day)throw Error('Missing recent date in shard: '+date);
    return day;
  }));
}
async function renderCatalogue(app,d,preview,recentDays){
  const years=d.years.slice().sort((a,b)=>String(b.year).localeCompare(String(a.year)));
  const first=String(years[0]?.year||'');
  const recent=recentDays.filter(day=>day.date.startsWith(first+'-'));
  const same=matchingRecent(preview,d);
  YEAR_GROUPS.clear();LOADED_YEAR_DAYS.clear();DAY_BY_DATE.clear();DAY_METADATA.clear();clearRaceDetails();
  for(const y of years){
    const year=String(y.year);
    YEAR_GROUPS.set(year,{summary:y.summary,catalogueDays:y.days});
    for(const day of y.days)DAY_METADATA.set(day.date,day);
  }
  if(first)registerYearDays(first,recent);
  if(!same){
    app.innerHTML=years.map((y,i)=>renderYearGroup(String(y.year),y.summary,i===0,i===0?recent:null)).join('');
    showReplayNote(app,d);
  }else{
    const template=document.createElement('template');
    template.innerHTML=renderYearSummary(first,years[0].summary,true);
    app.querySelector('.year-heading .day-summary').replaceWith(template.content.querySelector('.day-summary'));
    for(const y of years.slice(1))insertYearGroup(app,String(y.year),renderYearGroup(String(y.year),y.summary,false));
  }
  const panel=first?document.getElementById('year-days-'+first):null;
  if(panel){
    panel.dataset.loading='true';
    try{await appendDayCards(panel,years[0].days);panel.dataset.ready='true';}
    finally{delete panel.dataset.loading;}
  }
  if(!years.length)app.innerHTML='<div class="empty">表示できるレースがまだありません。</div>';
}

async function boot(){
  const app=document.getElementById('app');
  const catalogueRequest=readCatalogue();
  let preview=null;
  try{
    YEAR_GROUPS.clear();LOADED_YEAR_DAYS.clear();DAY_BY_DATE.clear();ARCHIVE_LOADED_FILES.clear();
    preview=await recentSnapshot();
    if(preview){
      const year=preview.days[0].date.slice(0,4);
      const days=registerYearDays(year,preview.days);
      app.innerHTML=renderYearGroup(year,null,true,days);
      const panel=document.getElementById('year-days-'+year);
      panel.dataset.loading='true';
      showReplayNote(app,preview);
        // Allow the browser to paint the recent dates before requesting the annual payload.
      await yieldToPage();
    }
    const catalogue=await catalogueRequest;
    if(catalogue){
      let recent;
      try{recent=await resolveCatalogueRecent(catalogue,preview);}
      catch(error){console.warn('Catalogue recent recovery unavailable:',error);}
      if(recent){await renderCatalogue(app,catalogue,preview,recent);await restoreRecoveredDate();return;}
    }
    const past=archiveIndex();
    const data=await fetchList(LIST_ROOT+'live.json','./data/races.json','');
    const days=[...(data.days||[])].filter(day=>day.races?.length).sort((a,b)=>b.date.localeCompare(a.date));
    const samePreview=Boolean(preview&&data.snapshot===preview.snapshot&&days[0]?.date===preview.days[0]?.date);
    if(!samePreview){YEAR_GROUPS.clear();LOADED_YEAR_DAYS.clear();DAY_BY_DATE.clear();clearRaceDetails();}
    const grouped=new Map();
    for(const day of days){
      const year=day.date.slice(0,4);
      if(!grouped.has(year))grouped.set(year,[]);
      grouped.get(year).push(day);
    }
    for(const [year,group] of grouped){
      const loaded=registerYearDays(year,group);
      YEAR_GROUPS.set(year,{summary:overallSummary(loaded),days:loaded});
    }
    const years=[...YEAR_GROUPS.keys()].sort((a,b)=>b.localeCompare(a));
    if(!samePreview){
      app.innerHTML=years.map((year,i)=>{
        const entry=YEAR_GROUPS.get(year);
        return renderYearGroup(year,entry.summary,i===0,i===0?entry.days.slice(0,2):null);
      }).join('');
      showReplayNote(app,data);
    }else{
      const year=years[0],entry=YEAR_GROUPS.get(year);
      const group=app.querySelector('.year-group');
      const template=document.createElement('template');
      template.innerHTML=renderYearSummary(year,entry.summary,true);
      // Keep toggles and user interaction; only replace the provisional annual totals.
      group.querySelector('.year-heading .day-summary').replaceWith(template.content.querySelector('.day-summary'));
      for(const other of years.slice(1))insertYearGroup(app,other,renderYearGroup(other,YEAR_GROUPS.get(other).summary,false));
    }
    const first=years[0],panel=first?document.getElementById('year-days-'+first):null;
    if(panel){
      panel.dataset.loading='true';
      await yieldToPage();
      await appendDayCards(panel,YEAR_GROUPS.get(first).days.slice(2));
      panel.dataset.ready='true';delete panel.dataset.loading;
    }
    for(const entry of await past){
      const year=String(entry.year);
      if(!/^20[0-9]{2}$/.test(year)||YEAR_GROUPS.has(year)||!entry.summary)continue;
      YEAR_GROUPS.set(year,entry);
      insertYearGroup(app,year,renderYearGroup(year,entry.summary,false));
    }
    if(!YEAR_GROUPS.size)app.insertAdjacentHTML('beforeend','<div class="empty">表示できるレースがまだありません。</div>');
  }catch(error){
    console.error(error);
    if(!app.querySelector('.year-group'))app.innerHTML='<div class="error">レースデータを読み込めませんでした。data/races.json を確認してください。</div>';
    else app.insertAdjacentHTML('beforeend','<p class="error">一部のレースデータを表示できませんでした。再読み込みしてください。</p>');
  }
}

function initializeApp() {
  const backToTop = document.getElementById('back-to-top');
  backToTop?.addEventListener('click', () => {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
  bindDayToggles();
  lockHorizontalPull();
  boot();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initializeApp, { once: true });
} else {
  initializeApp();
}
