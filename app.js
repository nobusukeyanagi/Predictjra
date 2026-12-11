const VENUE_ORDER = { '札幌': 1, '函館': 2, '福島': 3, '新潟': 4, '東京': 5, '中山': 6, '中京': 7, '京都': 8, '阪神': 9, '小倉': 10 };
const STAKE_PER_RACE = 3000;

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
const POPULARITY_MODEL_VERSION = '2.0';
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
  return `<span class="${classes}" title="馬番 ${no} / ${frame}枠">${no}</span>`;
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

function judgement(race, prediction) {
  if (isDebutRace(race)) return '';
  if (!predictionSettled(race)) return '<span class="judgement pending">未確定</span>';
  return anyPredictionHit(race, prediction)
    ? '<span class="judgement hit">的中</span>'
    : '';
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

function raceNameCell(race) {
  return `<span class="venue">${race.venue}</span> ${race.raceNo}R`;
}

function payoutCellClass({ debut, settled, hit }) {
  if (debut) return 'payout-miss';
  if (!settled) return 'payout-neutral';
  return hit ? 'payout-hit' : 'payout-miss';
}

function renderYearSummary(year, summary, expanded) {
  const ready=Boolean(summary);
  summary=summary||{};
  return `<section class="day-card overall-card year-heading" aria-label="${year}年の成績">
    <div class="day-top overall-top">
      <div class="date-wrap"><span class="date-label">${year}年</span></div>
      <div class="day-summary">
        <div class="summary-item"><span class="summary-label">的中数</span><span class="summary-value">${ready ? summary.hits+' / '+summary.finishedCount : '—'}</span></div>
        <div class="summary-item"><span class="summary-label">単回収率</span><span class="summary-value${summary.winRecovery > 100 ? ' summary-profit' : ''}">${ready ? percent(summary.winRecovery) : '—'}</span></div>
        <div class="summary-item"><span class="summary-label">三回収率</span><span class="summary-value${summary.triRecovery > 100 ? ' summary-profit' : ''}">${ready ? percent(summary.triRecovery) : '—'}</span></div>
      </div>
      <button class="day-toggle year-toggle" type="button" aria-controls="year-days-${year}" aria-label="${year}年を${expanded ? '折りたたむ' : '開く'}" aria-expanded="${expanded}"><span class="day-toggle-icon" aria-hidden="true"></span></button>
    </div>
  </section>`;
}

const YEAR_GROUPS = new Map();
const LOADED_YEAR_DAYS = new Map();
const DAY_BY_DATE = new Map();
const ARCHIVE_LOADED_FILES = new Map();
const ARCHIVE_ROOT = './data/history_years/';
const LIST_ROOT = './data/race_lists/';
const yieldToPage = () => new Promise(resolve => setTimeout(resolve, 0));

function renderYearGroup(year, summary, expanded, days = null) {
  const rows = days ? days.map((day, i) => renderDay(day, expanded && i < 2)).join('') : '';
  return `<section class="year-group${expanded ? '' : ' year-collapsed'}" data-year="${year}">
    ${renderYearSummary(year, summary, expanded)}
    <div class="year-days" id="year-days-${year}"${expanded ? '' : ' hidden'}>${rows}</div>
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
    const res=await fetch(compactPath+query,{cache:'no-cache'});
    if(res.ok){const data=await res.json();if(Array.isArray(data.days))return data;}
  }catch(error){console.warn('Compact race list unavailable:',error);}
  const res=await fetch(originalPath+query,{cache:'no-cache'});
  if(!res.ok)throw Error('HTTP '+res.status);
  return res.json();
}
async function appendDayCards(panel, days){
  // Insert collapsed cards in small batches, leaving opportunities for paint and input.
  const existing=new Set([...panel.querySelectorAll('[data-day-date]')].map(card=>card.dataset.dayDate));
  const pending=days.filter(day=>!existing.has(day.date));
  for(let i=0;i<pending.length;i+=12){
    panel.insertAdjacentHTML('beforeend',pending.slice(i,i+12).map(day=>renderDay(day,false)).join(''));
    requestAnimationFrame(syncDesktopRaceCardWidths);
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
    if(entry?.days){
      await appendDayCards(panel,entry.days);
    }else{
      if(!entry||!Array.isArray(entry.files)||!entry.files.length)throw Error('Missing year files');
      const files=[...new Set(entry.files)].sort((a,b)=>b.localeCompare(a));
      if(files.some(file=>!/^\\d{4}-\\d{2}\\.json$/.test(file)||!file.startsWith(year+'-')))throw Error('Invalid history filename');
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
    requestAnimationFrame(syncDesktopRaceCardWidths);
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
            <tr class="column-row"><th>レース</th><th>格</th><th>本命</th><th>対抗</th><th>相手</th><th>結果</th><th>判定</th><th>単勝</th><th>三連単</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
}

function renderDay(day, initiallyExpanded = true) {
  const summary=daySummary(day);
  const dl=dateLabel(day.date);
  const collapsedClass = initiallyExpanded ? '' : ' is-collapsed';
  return `<section class="day-card${collapsedClass}" data-day-date="${day.date}">
    <div class="day-top">
      <div class="date-wrap"><span class="date-label">${dl}</span></div>
      <div class="day-summary">
        <div class="summary-item"><span class="summary-label">的中数</span><span class="summary-value">${summary.hits} / ${summary.predictedCount}</span></div>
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
      requestAnimationFrame(syncDesktopRaceCardWidths);
      return;
    }
    const card = toggle.closest('.day-card');
    if (!card) return;

    const collapsed = card.classList.toggle('is-collapsed');
    if(!collapsed){
      const content=card.querySelector('.day-content');
      const day=DAY_BY_DATE.get(card.dataset.dayDate);
      if(content&&day&&!content.querySelector('.race-table'))content.innerHTML=renderRaceTable(day);
      requestAnimationFrame(syncDesktopRaceCardWidths);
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

function syncDesktopRaceCardWidths() {
  const cards = [...document.querySelectorAll('.day-card')];

  if (window.innerWidth <= 760) {
    cards.forEach(card => { card.style.width = ''; });
    return;
  }

  const tables = [...document.querySelectorAll('.race-table')].filter(table => !table.closest('.year-days[hidden], .day-card.is-collapsed'));
  if (!tables.length) return;

  // Measure the actual rendered table width. This changes only the outer card;
  // no table column width is recalculated or overridden.
  const widestTable = Math.ceil(Math.max(
    ...tables.map(table => table.getBoundingClientRect().width)
  ));
  const cardWidth = widestTable + 2; // include the day-card's left/right border.

  cards.forEach(card => {
    card.style.width = `${cardWidth}px`;
  });
}

async function archiveIndex(){
  try{
    const res=await fetch(ARCHIVE_ROOT+'index.json',{cache:'no-cache'});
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
async function boot(){
  const app=document.getElementById('app');
  const past=archiveIndex();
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
      requestAnimationFrame(syncDesktopRaceCardWidths);
      // Allow the browser to paint the recent dates before requesting the annual payload.
      await yieldToPage();
    }
    const data=await fetchList(LIST_ROOT+'live.json','./data/races.json','');
    const days=[...(data.days||[])].filter(day=>day.races?.length).sort((a,b)=>b.date.localeCompare(a.date));
    const samePreview=Boolean(preview&&data.snapshot===preview.snapshot&&days[0]?.date===preview.days[0]?.date);
    if(!samePreview){YEAR_GROUPS.clear();LOADED_YEAR_DAYS.clear();DAY_BY_DATE.clear();}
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
    requestAnimationFrame(syncDesktopRaceCardWidths);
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
    requestAnimationFrame(syncDesktopRaceCardWidths);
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
  window.addEventListener('resize', syncDesktopRaceCardWidths, { passive: true });
  boot();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initializeApp, { once: true });
} else {
  initializeApp();
}
