// Run with Node 22.7+: node --test tests/params.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { renderParams, fmtValue } from '../static/js/ui.js';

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
  renderParams({
    effects: [{ name: 'helix', params: { turns } }],
    engine: { effect: 'helix', params: { turns: 1.75 } },
  }, (...args) => edits.push(args));
  assert.equal(output.textContent, '1.75');
  input.value = '2.25';
  input.oninput();
  assert.equal(output.textContent, '2.25');
  assert.equal(input['aria-valuetext'], '2.25');
  input.onchange();
  assert.deepEqual(edits, [['turns', 2.25]]);
});

test('parameter precision keeps existing units and trailing zeroes', () => {
  assert.equal(fmtValue({ step: 0.1, label: 'Scale' }, 2), '2.0 ×');
  assert.equal(fmtValue({ step: 0.05 }, 1), '1.00');
  assert.equal(fmtValue({ step: 10, label: 'Radius (mm)' }, 190), '190 mm');
});
