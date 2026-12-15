import assert from 'node:assert/strict';
import test from 'node:test';
import { renderUnitEditor } from '../static/js/ui.js';

test('mount picker shows the swap partner and distinguishes empty mounts', () => {
  const box = {}, select = {};
  globalThis.document = {
    querySelector(selector) {
      if (selector === '#unit') return box;
      if (selector === '#u-slot') return select;
      return { dataset: {}, classList: { toggle() {} } };
    },
  };
  const slots = Object.fromEntries(['top-1', 'top-2', 'deck-1', 'pump'].map(s => [s, [[0, 1, 2]]]));
  const units = ['top-1', 'top-2', 'pump'].map((slot, i) => ({
    slot, uid: i === 2 ? 'pump' : 'fan-' + i, kind: i === 2 ? 'pump' : 'fan', led_ids: [i],
  }));
  const state = { layout: { slots, units } };
  const patches = [];
  renderUnitEditor(state, 'fan-0', { onPatch: p => patches.push(p) });
  assert.match(box.innerHTML, /top-2 ⇄ fan-1/);
  assert.doesNotMatch(box.innerHTML, /pump/);
  for (const value of ['top-2', 'deck-1']) select.onchange({ target: { value } });
  assert.deepEqual(patches, [{ slot: 'top-2', swapWith: 'fan-1' }, { slot: 'deck-1', swapWith: null }]);
  renderUnitEditor(state, 'pump', {});
  assert.equal(select.disabled, true);
});
