const VENUE_ORDER = { '札幌': 1, '函館': 2, '福島': 3, '新潟': 4, '東京': 5, '中山': 6, '中京': 7, '京都': 8, '阪神': 9, '小倉': 10 };

function predictionTargetCountForIndex(horseCount) {
  return Math.min(Math.ceil(Number(horseCount || 0) / 2), 7);
}

function recentCompositeValuesForSingleEv(horse) {
  return (horse.recent || []).map(raw => {
    const parts = String(raw || '').split('/').map(Number);
    if (parts.length !== 3 || parts.some(v => !Number.isFinite(v))) return null;
    return parts[0] * 0.35 + parts[1] * 0.33 + parts[2] * 0.32;
  }).filter(Number.isFinite);
}

function singleWinStabilityForIndex(horse) {
  const values = recentCompositeValuesForSingleEv(horse);
  if (values.length < 2) return 0.50;
  const avg = values.reduce((sum, value) => sum + value, 0) / values.length;
  const variance = values.reduce((sum, value) => sum + (value - avg) ** 2, 0) / values.length;
  return Math.max(0, Math.min(1, 1 - Math.sqrt(variance) / 28));
}

function attachSingleEvScoresForIndex(detail) {
  const horses = detail.horses || [];
  if (!horses.length) return;

  const ability = new Map();
  const condition = new Map();
  const stability = new Map();
  horses.forEach(horse => {
    const total = Number(horse.total ?? 50);
    const recent = Number(horse.recentIndex ?? total);
    const today = Number(horse.today ?? total);
    const currentRun = Number(horse.currentRun ?? today);
    const currentFlow = Number(horse.currentFlow ?? horse.pace ?? today);
    const currentPower = Number(horse.currentPower ?? horse.course ?? today);
    ability.set(horse.no,
      0.44 * total + 0.18 * recent + 0.16 * today
      + 0.09 * currentRun + 0.06 * currentFlow + 0.07 * currentPower
    );
    condition.set(horse.no, Math.max(0, Math.min(1,
      (0.40 * currentRun + 0.30 * currentFlow + 0.30 * currentPower) / 100
    )));
    stability.set(horse.no, singleWinStabilityForIndex(horse));
  });

  const bestAbility = Math.max(...ability.values());
  const abilityWeights = horses.map(horse => Math.exp((ability.get(horse.no) - bestAbility) / 8));
  const abilitySum = abilityWeights.reduce((sum, value) => sum + value, 0) || 1;
  const marketWeights = horses.map(horse => {
    const rank = Math.max(1, Number(horse.expectedPopularity || horses.length));
    return 1 / ((rank + 0.35) ** 1.05);
  });
  const marketSum = marketWeights.reduce((sum, value) => sum + value, 0) || 1;

  horses.forEach((horse, index) => {
    const winProb = abilityWeights[index] / abilitySum;
    const marketProb = Math.max(marketWeights[index] / marketSum, 1e-9);
    const raw = (winProb / marketProb)
      * (0.82 + 0.36 * stability.get(horse.no))
      * (0.90 + 0.20 * condition.get(horse.no));
    horse.singleEVRaw = raw;
    horse.singleWinProb = winProb;
    horse.singleEV = Math.max(0, Math.min(99, Math.round(50 + 28 * Math.log(Math.max(raw, 1e-9)))));
  });
}

function buildPredictionFromIndex(detail) {
  const targetCount = predictionTargetCountForIndex(detail.horseCount);

  // 危険馬：想定1〜3番人気のうち総合評価が最も低い1頭。
  // 選定対象馬を決める前に除外する。
  const danger = detail.horses
    .filter(h => h.expectedPopularity <= 3)
    .sort((a, b) =>
      a.total - b.total ||
      a.recentIndex - b.recentIndex ||
      b.expectedPopularity - a.expectedPopularity ||
      b.no - a.no
    )[0];

  const selected = [...detail.horses]
    .filter(h => h.no !== danger?.no)
    .sort((a, b) =>
      b.total - a.total ||
      b.recentIndex - a.recentIndex ||
      a.no - b.no
    )
    .slice(0, targetCount);

  attachSingleEvScoresForIndex(detail);

  const bestTotal = Math.max(...selected.map(h => Number(h.total || 0)));
  const gapLimit = detail.horseCount <= 8 ? 9 : detail.horseCount <= 12 ? 8 : 7;
  const bestWinProb = Math.max(...selected.map(h => Number(h.singleWinProb || 0)));
  const safeMainCandidates = selected.filter(h =>
    Number(h.total || 0) >= bestTotal - gapLimit
    && Number(h.singleWinProb || 0) >= bestWinProb * 0.50
  );
  const main = [...(safeMainCandidates.length ? safeMainCandidates : [selected[0]])]
    .sort((a, b) =>
      Number(b.singleEVRaw || 0) - Number(a.singleEVRaw || 0) ||
      Number(b.total || 0) - Number(a.total || 0) ||
      Number(b.recentIndex || 0) - Number(a.recentIndex || 0) ||
      Number(a.no || 0) - Number(b.no || 0)
    )[0];

  const second = [...selected]
    .filter(h => h.no !== main?.no)
    .sort((a, b) =>
      b.expectedPopularity - a.expectedPopularity ||
      b.total - a.total ||
      a.no - b.no
    )[0];

  const opponents = selected
    .filter(h => h.no !== main?.no && h.no !== second?.no)
    .sort((a, b) =>
      b.total - a.total ||
      b.recentIndex - a.recentIndex ||
      a.no - b.no
    )
    .map(h => h.no);

  detail.horses.forEach(h => { h.excluded = h.no === danger?.no; });

  return {
    axes: [main?.no, second?.no].filter(Boolean),
    opponents,
    excluded: danger ? [danger.no] : []
  };
}

const yen = n => `${Number(n || 0).toLocaleString('ja-JP')}円`;
const percent = n => `${Number(n || 0).toFixed(1)}%`;
const RACE_DETAIL_CACHE = {};


function raceDetail(race) {
  if (!race?.raceId) return null;
  return RACE_DETAIL_CACHE[race.raceId]
    || race?.modelMeta?.indexDetail
    || null;
}

function predictionDisabledDetail(race) {
  const horseCount = Number(race?.horseCount || Object.keys(race?.horseNames || {}).length || Object.keys(race?.horseFrames || {}).length || 0);
  const names = race?.horseNames || {};
  const frameKeys = Object.keys(race?.horseFrames || {}).map(Number).filter(Number.isFinite);
  const nameKeys = Object.keys(names).map(Number).filter(Number.isFinite);
  const numbers = [...new Set([...nameKeys, ...frameKeys, ...Array.from({ length: horseCount }, (_, i) => i + 1)])]
    .filter(no => no > 0 && (!horseCount || no <= horseCount))
    .sort((a, b) => a - b);
  return {
    title: race?.modelMeta?.indexDetail?.title || `${race?.venue || ''}${race?.raceNo || ''}R ${race?.raceName || ''}`.trim(),
    horseCount: horseCount || numbers.length,
    logicVersion: race?.modelMeta?.version || '',
    predictionDisabled: true,
    prediction: { axes: [], opponents: [], excluded: [] },
    horses: numbers.map(no => ({
      no,
      name: String(names[String(no)] ?? names[no] ?? `馬番${no}`),
      expectedPopularity: 0, total: 0, rank: 0, recentIndex: 0, today: 0, singleEV: 0,
      recent: ['00/00/00','00/00/00','00/00/00','00/00/00','00/00/00'],
      todayParts: '00/00/00', pace: 0, course: 0, excluded: false
    }))
  };
}

function syncRaceDetailFromData(race, dayDate) {
  if (!race?.raceId) return;
  if (isDebutRace(race)) {
    const disabledDetail = predictionDisabledDetail(race);
    disabledDetail.date = dayDate || disabledDetail.date || '';
    RACE_DETAIL_CACHE[race.raceId] = disabledDetail;
    return;
  }
  // Only the actual race metadata can provide a legacy fallback.
  const detail = race?.modelMeta?.indexDetail;
  if (!detail) return;

  const danger = new Set(
    (race?.danger || race?.prediction?.excluded || detail?.prediction?.excluded || [])
      .map(Number)
  );

  const horseCount = Number(detail.horseCount || race.horseCount || detail.horses?.length || 0);
  if (race.prediction) {
    RACE_DETAIL_CACHE[race.raceId] = {
      horseCount,
      prediction: {axes:[...(race.prediction.axes || [])],opponents:[...(race.prediction.opponents || [])],excluded:[...danger]}
    };
    return;
  }
  const popularity = race?.modelMeta?.estimatedPopularity || {};
  detail.horseCount = horseCount;
  detail.title = detail.title || `${race.venue}${race.raceNo}R`;
  detail.date = dayDate || detail.date || '';
  detail.logicVersion = race?.modelMeta?.version || detail.logicVersion || '';
  detail.promotedTheory = race?.modelMeta?.labReplay?.theoryNumber || race?.modelMeta?.labProduction?.id || null;

  detail.horses.forEach(horse => {
    const rank = Number(popularity[String(horse.no)] ?? popularity[horse.no] ?? horse.expectedPopularity);
    if (Number.isFinite(rank) && rank > 0) horse.expectedPopularity = rank;
    horse.excluded = danger.has(Number(horse.no));
  });
  if (detail.horses.some(horse => !Number.isFinite(Number(horse.singleEV)))) {
    attachSingleEvScoresForIndex(detail);
  }

  detail.prediction = buildPredictionFromIndex(detail);
  RACE_DETAIL_CACHE[race.raceId] = detail;
}

function effectiveHorseCount(race) {
  return raceDetail(race)?.horseCount || race?.horseCount;
}

function effectivePrediction(race) {
  if (isDebutRace(race)) return { axes: [], opponents: [], excluded: [] };
  return raceDetail(race)?.prediction || race?.prediction || { axes: [], opponents: [], excluded: [] };
}

function frameNumber(horseNo, horseCount) {
  const n = Math.max(Number(horseCount) || Number(horseNo), Number(horseNo));
  const h = Number(horseNo);
  if (n <= 8) return Math.min(h, 8);
  const base = Math.floor(n / 8);
  const extra = n % 8;
  let cursor = 1;
  for (let frame = 1; frame <= 8; frame++) {
    const count = base + (frame > 8 - extra ? 1 : 0);
    if (h >= cursor && h < cursor + count) return frame;
    cursor += count;
  }
  return 8;
}

function singleWinMain(race, prediction) {
  return Number(prediction?.axes?.[0]);
}

function mainHorseWon(race, prediction) {
  const main = singleWinMain(race, prediction);
  if (!Number.isFinite(main)) return false;
  const firstPlace = race?.result?.settledPlaces?.[0] || race?.result?.places?.[0] || [];
  return firstPlace.map(Number).includes(main);
}

function isDebutClass(value) {
  const text=String(value??'').normalize('NFKC').trim();
  return text==='新'||/新馬|メイク\s*デビュー/i.test(text);
}
function hasDebutClass(race) {
  const detail=race?.modelMeta?.indexDetail;
  return [race?.raceGrade,race?.grade,race?.raceClass,race?.classHint,
    race?.raceName,race?.predictionDisabledReason,detail?.title,
    detail?.raceConditions?.raceClass,detail?.raceConditions?.grade].some(isDebutClass);
}
function isDebutRace(race) {
  return race?.predictionDisabled===true||hasDebutClass(race);
}

function hasPublishedPrediction(race) {
  if (isDebutRace(race)) return false;
  return Array.isArray(race?.prediction?.axes) && race.prediction.axes.length === 2;
}

function predictionSettled(race) {
  return hasPublishedPrediction(race)
    && (race?.status === 'hit' || race?.status === 'miss')
    && Array.isArray(race?.result?.places)
    && race.result.places.length > 0;
}

function coveredTrifecta(prediction, horses) {
  const axes = (prediction?.axes || []).map(Number);
  const opponents = new Set((prediction?.opponents || []).map(Number));
  const combo = new Set((horses || []).map(Number));
  return axes.length === 2 && new Set(axes).size === 2
    && axes.every(n => !opponents.has(n) && combo.has(n))
    && (horses || []).length === 3 && combo.size === 3
    && [...combo].filter(n => opponents.has(n)).length === 1;
}

function trifectaReturn(race, prediction = effectivePrediction(race)) {
  if (!predictionSettled(race)) return 0;
  return (race?.result?.trifectas || []).reduce((sum, item) =>
    sum + (coveredTrifecta(prediction, item.horses) ? Number(item.payout || 0) : 0), 0);
}

function trifectaHit(race) {
  return trifectaReturn(race) > 0;
}

function winReturn(race, prediction = effectivePrediction(race)) {
  if (!predictionSettled(race) || !mainHorseWon(race, prediction)) return 0;
  const main = singleWinMain(race, prediction);
  return (race?.result?.winPayouts || []).reduce((sum, item) =>
    sum + ((item?.horses || []).map(Number).includes(main) ? Number(item?.payout || 0) : 0), 0);
}

function anyPredictionHit(race, prediction = effectivePrediction(race)) {
  if (!predictionSettled(race)) return false;
  return mainHorseWon(race, prediction) || trifectaHit(race);
}

function performanceSummary(races) {
  const predicted = races.filter(hasPublishedPrediction);
  const finished = predicted.filter(predictionSettled);
  const hits = finished.filter(r => anyPredictionHit(r, effectivePrediction(r))).length;
  const winPayout = finished.reduce((sum, r) => sum + winReturn(r, effectivePrediction(r)), 0);
  const winStake = finished.length * 100;
  const triPayout = finished.reduce((sum, r) => sum + trifectaReturn(r), 0);
  const triStake = finished.reduce((sum, r) => sum + 600 * (effectivePrediction(r).opponents || []).length, 0);
  return {
    hits,
    predictedCount: predicted.length,
    finishedCount: finished.length,
    winRecovery: winStake ? winPayout / winStake * 100 : 0,
    triRecovery: triStake ? triPayout / triStake * 100 : 0,
  };
}

function daySummary(day) {
  return performanceSummary(day.races || []);
}

function overallSummary(days) {
  const races = days.flatMap(day => day.races || []);
  return performanceSummary(races);
}


function clearRaceDetails(){for(const key of Object.keys(RACE_DETAIL_CACHE))delete RACE_DETAIL_CACHE[key];}
if(typeof module==='object'&&module.exports)module.exports={syncRaceDetailFromData,clearRaceDetails,daySummary,overallSummary,effectivePrediction,effectiveHorseCount,frameNumber,coveredTrifecta,isDebutClass,hasDebutClass,isDebutRace,hasPublishedPrediction,predictionSettled,winReturn,trifectaReturn};
