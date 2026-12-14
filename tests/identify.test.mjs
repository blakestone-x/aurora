// Run with Node 22.7+: node --test tests/identify.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { renderUnitEditor, setOverlay } from '../static/js/ui.js';

test('Identify follows the streamed target across selection, rebuild, sweep and Off', () => {
  const tag = { style: {} };
  let button = null;
  globalThis.document = {
    querySelector(selector) {
      if (selector === '#overlay-tag') return tag;
      if (selector === '#identify-btn') return button;
      return {};
    },
  };
  const state = { layout: {
    slots: { 'top-1': [[0, 1, 2]], 'top-2': [[3, 4, 5]] },
    units: [0, 1].map(i => ({ uid: 'fan-' + i, slot: 'top-' + (i + 1), led_ids: [i] })),
  } };
  function select(uid) {
    button = { dataset: {}, classList: {
      toggle(name, active) { this[name] = active; },
    } };
    renderUnitEditor(state, uid, {});
  }

  // The initial WS snapshot may arrive before there is any selection.
  setOverlay('fan-1', 'identify');
  select('fan-0');
  assert.equal(button.classList.identifying, false);
  assert.equal(tag.textContent, 'IDENTIFY · fan-1');
  select('fan-1');
  assert.equal(button.classList.identifying, true);
  select('fan-1'); // editor rebuilt after a calibration edit
  assert.equal(button.classList.identifying, true);

  setOverlay('fan-0', 'identify');
  assert.equal(button.classList.identifying, false);
  setOverlay('fan-1', 'identify');
  setOverlay('fan-1', 'sweep');
  assert.equal(tag.textContent, 'SWEEP · fan-1');
  assert.equal(button.classList.identifying, false);

  setOverlay('fan-1', 'identify');
  assert.equal(button.classList.identifying, true);
  setOverlay(null, null);
  assert.equal(button.classList.identifying, false);
  assert.equal(tag.style.display, 'none');
});
