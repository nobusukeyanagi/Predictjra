const VENUE_ORDER = { '札幌': 1, '函館': 2, '福島': 3, '新潟': 4, '東京': 5, '中山': 6, '中京': 7, '京都': 8, '阪神': 9, '小倉': 10 };

/*
 * 想定人気（想人）モデル
 * ------------------------------------------------------------
 * 実運用時の入力に「当日オッズ・実人気・馬体重/増減」は使用しない。
 * 実人気は過去レースで係数を検証する教師ラベルとしてのみ利用する。
 *
 * popularityFactors は 0〜100 の事前情報スコア。
 * 各プロフィールで利用可能な要素だけを再正規化して加重平均するため、
 * レース区分や取得できるデータに応じて共通ロジックを流用できる。
 */
// 過去レースの実人気は想定人気モデルの検証・学習用ラベルとしてのみ扱い、
// 対象となる将来レース自身の実人気は想人算出時に参照しない。

const POPULARITY_PROFILES = {
  // OP・L・重賞：格、騎手、レーティングも市場評価に強く反映
  open: {
    recent: .32,
    class: .22,
    consistency: .06,
    jockey: .12,
    trainer: .06,
    rating: .08,
    upward: .08,
    age: .06
  },
  // 1勝・2勝・3勝：現級実績と上昇度を重視
  class: {
    recent: .42,
    class: .13,
    consistency: .11,
    jockey: .10,
    trainer: .05,
    rating: .05,
    upward: .10,
    age: .04
  },
  // 未勝利：前走〜2走前の見栄えと安定度を最重視
  maiden: {
    recent: .52,
    class: .04,
    consistency: .13,
    jockey: .12,
    trainer: .06,
    rating: .02,
    upward: .09,
    age: .02
  },
  // 障害：障害の直近内容と障害クラス実績を中心に評価
  jump: {
    recent: .50,
    class: .17,
    consistency: .10,
    jockey: .11,
    trainer: .05,
    rating: .04,
    upward: .03
  },
  // 新馬：近走がないため馬情報専用
  debut: {
    bloodline: .25,
    siblings: .15,
    jockey: .20,
    trainer: .20,
    breeder: .08,
    owner: .05,
    coursePedigree: .07
  }
};

function popularityScore(horse, detail) {
  const profileName = detail.popularityProfile || 'class';
  const weights = POPULARITY_PROFILES[profileName] || POPULARITY_PROFILES.class;
  const factors = horse.popularityFactors || {};
  let total = 0;
  let weightTotal = 0;

  Object.entries(weights).forEach(([key, weight]) => {
    const value = Number(factors[key]);
    if (!Number.isFinite(value)) return;
    total += value * weight;
    weightTotal += weight;
  });

  return weightTotal ? total / weightTotal : Number(horse.recentIndex || 0);
}

function assignExpectedPopularities(detail) {
  const ranked = detail.horses
    .map(horse => ({ horse, score: popularityScore(horse, detail) }))
    .sort((a, b) =>
      b.score - a.score ||
      Number(b.horse.recentIndex || 0) - Number(a.horse.recentIndex || 0) ||
      a.horse.no - b.horse.no
    );

  ranked.forEach(({ horse, score }, index) => {
    horse.popularityScore = Math.round(score);
    horse.expectedPopularity = index + 1;
  });
}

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

function finalizeIndexDetail(detail) {
  assignExpectedPopularities(detail);
  detail.prediction = buildPredictionFromIndex(detail);
  return detail;
}

const RACE_INDEX_DETAILS = {
  '202601010811': {
    title: '札幌11R 札幌記念',
    horseCount: 16,
    popularityProfile: 'open',
    horses: [
      { no: 1, name: 'オニャンコポン', recent: ['88/79/83','61/72/55','63/69/50','64/61/48','66/74/60'], recentIndex: 68, popularityFactors: { recent: 66, class: 80, consistency: 60, jockey: 74, trainer: 72, rating: 76, upward: 60, age: 65 }, pace: 58, course: 64, today: 61, total: 65, rank: 14 },
      { no: 2, name: 'イガッチ', recent: ['52/45/44','74/79/73','88/84/80','73/73/66','83/73/68'], recentIndex: 66, popularityFactors: { recent: 68, class: 66, consistency: 74, jockey: 72, trainer: 70, rating: 70, upward: 82, age: 95 }, pace: 66, course: 62, today: 64, total: 65, rank: 15 },
      { no: 3, name: 'ピンクジン', recent: ['70/73/65','62/67/50','55/57/47','75/70/65','72/68/62'], recentIndex: 63, popularityFactors: { recent: 62, class: 62, consistency: 70, jockey: 65, trainer: 64, rating: 64, upward: 65, age: 80 }, pace: 61, course: 68, today: 65, total: 64, rank: 16 },
      { no: 4, name: 'マジックサンズ', recent: ['73/81/76','86/87/79','77/83/75','74/78/59','82/85/74'], recentIndex: 78, popularityFactors: { recent: 84, class: 86, consistency: 74, jockey: 88, trainer: 90, rating: 84, upward: 82, age: 95 }, pace: 82, course: 82, today: 82, total: 80, rank: 4 },
      { no: 5, name: 'エコロヴァルツ', recent: ['45/47/55','86/88/86','91/89/85','78/88/74','85/86/79'], recentIndex: 73, popularityFactors: { recent: 76, class: 88, consistency: 78, jockey: 83, trainer: 74, rating: 86, upward: 72, age: 90 }, pace: 81, course: 74, today: 78, total: 75, rank: 11 },
      { no: 6, name: 'ローシャムパーク', recent: ['89/88/86','77/82/65','49/51/52','84/90/78','77/82/68'], recentIndex: 75, popularityFactors: { recent: 78, class: 93, consistency: 70, jockey: 80, trainer: 88, rating: 93, upward: 70, age: 65 }, pace: 76, course: 70, today: 73, total: 74, rank: 13 },
      { no: 7, name: 'ショウヘイ', recent: ['63/73/69','93/91/94','59/67/61','91/94/91','92/95/93'], recentIndex: 79, popularityFactors: { recent: 82, class: 94, consistency: 83, jockey: 98, trainer: 95, rating: 91, upward: 88, age: 95 }, pace: 88, course: 68, today: 78, total: 79, rank: 5 },
      { no: 8, name: 'サクラファレル', recent: ['88/84/76','92/87/80','78/78/76','94/81/72','96/83/69'], recentIndex: 82, popularityFactors: { recent: 88, class: 78, consistency: 92, jockey: 94, trainer: 96, rating: 84, upward: 96, age: 95 }, pace: 91, course: 96, today: 94, total: 87, rank: 1 },
      { no: 9, name: 'マイネルモーント', recent: ['86/81/84','69/76/60','83/79/76','82/84/80','55/57/57'], recentIndex: 76, popularityFactors: { recent: 80, class: 78, consistency: 82, jockey: 80, trainer: 76, rating: 80, upward: 84, age: 80 }, pace: 78, course: 70, today: 74, total: 75, rank: 9 },
      { no: 10, name: 'アドマイヤテラ', recent: ['91/97/96','95/96/96','67/78/69','評価外','89/90/87'], recentIndex: 89, popularityFactors: { recent: 96, class: 98, consistency: 90, jockey: 91, trainer: 95, rating: 98, upward: 92, age: 90 }, pace: 77, course: 73, today: 75, total: 83, rank: 2 },
      { no: 11, name: 'アラタ', recent: ['67/73/61','75/79/66','67/73/57','82/78/76','91/86/86'], recentIndex: 71, popularityFactors: { recent: 70, class: 85, consistency: 67, jockey: 78, trainer: 72, rating: 83, upward: 60, age: 45 }, pace: 69, course: 93, today: 81, total: 75, rank: 10 },
      { no: 12, name: 'ゼンダンハヤブサ', recent: ['91/87/90','78/78/68','82/82/69','74/75/65','87/80/68'], recentIndex: 79, popularityFactors: { recent: 86, class: 76, consistency: 82, jockey: 76, trainer: 70, rating: 78, upward: 95, age: 95 }, pace: 73, course: 67, today: 70, total: 75, rank: 8 },
      { no: 13, name: 'グランディア', recent: ['91/90/92','84/84/82','89/88/88','89/86/86','54/61/49'], recentIndex: 85, popularityFactors: { recent: 90, class: 82, consistency: 92, jockey: 85, trainer: 98, rating: 83, upward: 92, age: 65 }, pace: 83, course: 69, today: 76, total: 81, rank: 3 },
      { no: 14, name: 'レディネス', recent: ['63/64/52','86/92/84','93/91/86','51/52/44','48/52/58'], recentIndex: 75, popularityFactors: { recent: 74, class: 80, consistency: 65, jockey: 78, trainer: 75, rating: 78, upward: 76, age: 95 }, pace: 84, course: 84, today: 84, total: 79, rank: 6 },
      { no: 15, name: 'シェイクユアハート', recent: ['50/49/57','95/94/95','87/90/85','94/93/94','88/88/88'], recentIndex: 79, popularityFactors: { recent: 80, class: 90, consistency: 80, jockey: 70, trainer: 72, rating: 92, upward: 78, age: 80 }, pace: 85, course: 70, today: 78, total: 78, rank: 7 },
      { no: 16, name: 'ホウオウビスケッツ', recent: ['58/74/62','42/47/51','73/86/68','94/91/91','78/81/73'], recentIndex: 67, popularityFactors: { recent: 70, class: 95, consistency: 72, jockey: 85, trainer: 82, rating: 93, upward: 65, age: 80 }, pace: 87, course: 84, today: 86, total: 74, rank: 12 }
    ]
  }
};

Object.values(RACE_INDEX_DETAILS).forEach(finalizeIndexDetail);

const yen = n => `${Number(n || 0).toLocaleString('ja-JP')}円`;
const percent = n => `${Number(n || 0).toFixed(1)}%`;
const RACE_DETAIL_CACHE = {};


function raceDetail(race) {
  if (!race?.raceId) return null;
  return RACE_DETAIL_CACHE[race.raceId]
    || race?.modelMeta?.indexDetail
    || RACE_INDEX_DETAILS[race.raceId]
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
  const detail = race?.modelMeta?.indexDetail || RACE_INDEX_DETAILS[race.raceId];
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
  const firstPlace = race?.result?.places?.[0] || [];
  return firstPlace.map(Number).includes(main);
}

function isDebutRace(race) {
  if (race?.predictionDisabledReason === '新馬戦' || race?.predictionDisabled === true) return true;
  const title = race?.modelMeta?.indexDetail?.title || '';
  const raceName = race?.raceName || '';
  return String(title).includes('新馬') || String(raceName).includes('新馬');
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
if(typeof module==='object'&&module.exports)module.exports={syncRaceDetailFromData,clearRaceDetails,daySummary,overallSummary,effectivePrediction,effectiveHorseCount,frameNumber,coveredTrifecta};
