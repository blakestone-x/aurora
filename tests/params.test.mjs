// Run with Node 22.7+: node --test tests/params.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { renderParams, updateParams, fmtValue } from '../static/js/ui.js';

test('Helix reports the quarter turn selected, visually and to screen readers', () => {
  const output = {};
  let input;
  globalThis.document = {
    querySelector: () => ({ appendChild() {} }),
    createElement(tag) {
      if (tag === 'input') return input = { setAttribute(k, v) { this[k] = v; } };
      return { appendChild() {}, querySelector: () => output };
    },
  };
  const turns = { label: 'Turns', min: 0.5, max: 5, step: 0.25, default: 2 };
  const edits = [];
  const state = {
    effects: [{ name: 'helix', params: { turns } }],
    engine: { effect: 'helix', params: { turns: 1.75 } },
  };
  renderParams(state, (...args) => edits.push(args));
  assert.equal(output.textContent, '1.75');
  input.value = '2.25';
  input.oninput();
  assert.equal(output.textContent, '2.25');
  assert.equal(input['aria-valuetext'], '2.25');
  state.engine.effect = 'plasma'; // A remote switch must not retarget the edit.
  input.onchange();
  assert.deepEqual(edits, [['turns', 2.25, 'helix']]);
});

test('parameter precision keeps existing units and trailing zeroes', () => {
  assert.equal(fmtValue({ step: 0.1, label: 'Scale' }, 2), '2.0 ×');
  assert.equal(fmtValue({ step: 0.05 }, 1), '1.00');
  assert.equal(fmtValue({ step: 10, label: 'Radius (mm)' }, 190), '190 mm');
});

test('stream refresh keeps the slider and respects drags and unfinished writes', async () => {
  const output = {};
  let input;
  globalThis.document = {
    querySelector: () => ({ appendChild() {} }),
    createElement(tag) {
      if (tag === 'input') return input = { setAttribute(k, v) { this[k] = v; } };
      return { appendChild() {}, querySelector: () => output };
    },
  };
  const turns = { label: 'Turns', min: 0.5, max: 5, step: 0.25, default: 2 };
  let finish;
  renderParams({
    effects: [{ name: 'helix', params: { turns } }],
    engine: { effect: 'helix', params: {} },
  }, () => new Promise(resolve => { finish = resolve; }));
  const slider = input;
  updateParams({ turns: 3.25 });
  assert.equal(input, slider);
  assert.equal(Number(input.value), 3.25);
  assert.equal(output.textContent, '3.25');
  assert.equal(input['aria-valuetext'], '3.25');
  input.value = '1.75';
  input.oninput();
  updateParams({ turns: 3.25 });
  assert.equal(input.value, '1.75');
  const write = input.onchange();
  updateParams({ turns: 3.25 });
  assert.equal(output.textContent, '1.75');
  finish();
  await write;
  updateParams({ turns: 2.5 });
  assert.equal(output.textContent, '2.50');
  renderParams({ effects: [], engine: { effect: 'off' } }, () => {});
  updateParams({ turns: 2 });
  assert.equal(output.textContent, '2.50', 'detached controls are no longer updated');
});
