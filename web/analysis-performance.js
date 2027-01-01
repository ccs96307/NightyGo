// Measurements come from live worker updates, never from cached previews,
// requested visit budgets or wall time between UI paints.
const labels = {
  en: ['Performance', 'visits/s', 'Inference', 'Cache hit', 'Batch', 'New visits in the last second', 'Average time per neural network dispatch', 'Fraction of cache lookups that hit', 'Adaptive batch size'],
  'zh-Hant': ['即時效能', '次／秒', '推論耗時', '快取命中率', '批次大小', '過去一秒新增的搜尋次數', '每次神經網路運算的平均耗時', '快取查詢成功的比例', '自動調整的批次大小'],
  'zh-Hans': ['实时性能', '次／秒', '推理耗时', '缓存命中率', '批次大小', '过去一秒新增的搜索次数', '每次神经网络计算的平均耗时', '缓存查询成功的比例', '自动调整的批次大小'],
  ja: ['処理性能', '回／秒', '推論時間', 'ヒット率', 'バッチ', '直近1秒間の探索回数', 'ニューラルネットの実行1回あたりの平均時間', 'キャッシュのヒット率', '自動調整されたバッチサイズ'],
  ko: ['실시간 성능', '회/초', '추론 시간', '캐시 적중률', '배치 크기', '지난 1초간 추가된 탐색 횟수', '신경망 실행당 평균 소요 시간', '캐시 조회 중 적중한 비율', '자동 조정된 배치 크기'],
};

const missing = '—';
const measured = n => Number.isFinite(n) && n >= 0;

export function formatPerformance(data) {
  const {vps, inferenceMs, hitRate, rows} = data ?? {};
  return {
    vps: measured(vps) ? String(Number(vps.toFixed(1))) : missing,
    inferenceMs: measured(inferenceMs) ? inferenceMs.toFixed(2) + ' ms' : missing,
    hitRate: measured(hitRate) && hitRate <= 1 ? (hitRate * 100).toFixed(1) + '%' : missing,
    rows: Number.isInteger(rows) && rows >= 1 && rows <= 8 ? 'B' + rows : missing,
  };
}

export function installAnalysisPerformance(before, translations) {
  for (const [locale, values] of Object.entries(labels)) {
    const [perfTitle, perfUnit, perfTime, perfHits, perfBatch, perfSpeedHint,
      perfTimeHint, perfHitsHint, perfBatchHint] = values;
    Object.assign(translations[locale], {perfTitle, perfUnit, perfTime, perfHits, perfBatch,
      perfSpeedHint, perfTimeHint, perfHitsHint, perfBatchHint});
  }
  before.insertAdjacentHTML('beforebegin', [
    '<details id="analysis-performance" hidden>',
    '<summary>',
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12h5l3-8 4 16 3-8h5"/></svg>',
    '<span data-i18n="perfTitle"></span>',
    '<span class="perf-speed" data-i18n-title="perfSpeedHint"><b data-metric="vps"></b> <span data-i18n="perfUnit"></span></span>',
    '<svg class="perf-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>',
    '</summary><dl>',
    '<div data-i18n-title="perfTimeHint"><dt data-i18n="perfTime"></dt><dd data-metric="inferenceMs"></dd></div>',
    '<div data-i18n-title="perfHitsHint"><dt data-i18n="perfHits"></dt><dd data-metric="hitRate"></dd></div>',
    '<div data-i18n-title="perfBatchHint"><dt data-i18n="perfBatch"></dt><dd data-metric="rows"></dd></div>',
    '</dl></details>',
  ].join(''));
  const panel = before.previousElementSibling;
  const fields = [...panel.querySelectorAll('[data-metric]')];

  function update(data) {
    const values = formatPerformance(data);
    for (const field of fields) {
      const value = values[field.dataset.metric];
      if (field.textContent !== value) field.textContent = value;
    }
    panel.hidden = !data;
  }
  return {update, clear: () => update(null)};
}
