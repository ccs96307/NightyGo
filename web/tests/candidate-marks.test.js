import assert from 'node:assert/strict';
import test from 'node:test';
import {candidateMark, formatPointLoss} from '../candidate-marks.js';

test('marker hue follows mover-relative point loss, including exact KaTrain band boundaries', () => {
  for (const [loss, hex] of [[-4,'#1e9600'],[0.49,'#1e9600'],[0.5,'#abe62e'],[1.5,'#f2f200'],[3,'#e6661a'],[6,'#cc0000'],[12,'#72216b']]) {
    const mark = candidateMark(-4, {scoreLead:-4-loss, loc:13, winrate:.5, visits:30}, 6);
    assert.equal(mark.band.color,hex);
    assert.ok(Math.abs(mark.loss - Math.max(0,loss)) < 1e-9);
  }
  assert.equal(candidateMark(null,{scoreLead:0},1).band,null);
  assert.equal(candidateMark(5,{winrate:.5},1).band,null);
});

test('engine recommendation and existing variations stay legible at low visits', () => {
  const candidate = {scoreLead:2, loc:0, visits:24};
  assert.equal(candidateMark(3,candidate,0).best,true);
  assert.equal(candidateMark(3,candidate,0).tentative,false);
  assert.equal(candidateMark(3,candidate,5).tentative,true);
  assert.equal(candidateMark(3,candidate,5,true).tentative,false);
  assert.equal(candidateMark(3,{...candidate,visits:25},5).tentative,false);
});

test('displayed loss respects the same boundary as the painted band', () => {
  assert.equal(formatPointLoss(.49), '<0.5');
  assert.equal(formatPointLoss(.5), '0.5');
  assert.equal(formatPointLoss(11.99), '<12.0');
  assert.equal(formatPointLoss(1.09), '1.1');
});
