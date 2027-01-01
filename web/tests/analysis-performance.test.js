import assert from 'node:assert/strict';
import test from 'node:test';
import {formatPerformance, installAnalysisPerformance} from '../analysis-performance.js';

test('only sampled visits, dispatch latency, cache fraction and adaptive batch are shown', () => {
  assert.deepEqual(formatPerformance({vps:124.25, inferenceMs:5.123, hitRate:0.912, rows:8}),
    {vps:'124.3', inferenceMs:'5.12 ms', hitRate:'91.2%', rows:'B8'});
  assert.deepEqual(formatPerformance({vps:0, inferenceMs:0, hitRate:0, rows:1}),
    {vps:'0', inferenceMs:'0.00 ms', hitRate:'0.0%', rows:'B1'});
  assert.equal(formatPerformance({hitRate:1}).hitRate,'100.0%');
});

test('missing or invalid measurements are never substituted with zero or target visits', () => {
  const unknown = {vps:'—', inferenceMs:'—', hitRate:'—', rows:'—'};
  for (const data of [
    undefined, null, {visits:200, rootVisits:300},
    {vps:null, inferenceMs:null, hitRate:null, rows:null},
    {vps:NaN, inferenceMs:-1, hitRate:90, rows:0},
    {vps:'22', inferenceMs:Infinity, hitRate:-0.2, rows:9},
    {vps:-1, inferenceMs:undefined, hitRate:NaN, rows:2.5},
  ]) assert.deepEqual(formatPerformance(data),unknown);
});

test('clearing removes stale values without recreating the disclosure or losing language labels', () => {
  const fields = Object.keys(formatPerformance()).map(metric => ({dataset:{metric}}));
  const panel = {open:true, hidden:true, querySelectorAll:() => fields};
  const languages = Object.fromEntries(['en','zh-Hant','zh-Hans','ja','ko'].map(key => [key,{}]));
  let template;
  const meter = installAnalysisPerformance({
    previousElementSibling:panel, insertAdjacentHTML:(_, html) => { template = html; },
  },languages);
  const labels = [...template.matchAll(/data-i18n(?:-title)?="([^"]+)"/g)];
  assert.equal(labels.length,9);
  for (const locale of Object.values(languages)) {
    for (const [,key] of labels) assert.ok(locale[key]?.length);
  }
  meter.update({vps:102, hitRate:0.5, rows:4});
  assert.equal(panel.hidden,false);
  assert.deepEqual(fields.map(field => field.textContent),['102','—','50.0%','B4']);
  meter.update({inferenceMs:2.5});
  assert.deepEqual(fields.map(field => field.textContent),['—','2.50 ms','—','—']);
  meter.clear();
  assert.equal(panel.hidden,true);
  assert.equal(panel.open,true);
  assert.ok(fields.every(field => field.textContent === '—'));
  meter.update({vps:0});
  assert.equal(panel.hidden,false);
  meter.update(undefined);
  assert.equal(panel.hidden,true);
});
