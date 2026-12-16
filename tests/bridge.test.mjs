// Run with Node 22.7+: node --test tests/bridge.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { createBridge } from '../static/js/bridge.js';

test('slot edits move the meter gaps and hit targets without dropping the live frame', () => {
  globalThis.devicePixelRatio = 1;
  globalThis.ResizeObserver = class { observe() {} };
  const labels = [], bars = [], selected = [], hovered = [];
  const events = {};
  const ctx = {
    setTransform() {},
    clearRect() { labels.length = bars.length = 0; },
    measureText(text) { return { width: text.length * 6 }; },
    fillText(text) { labels.push(text); },
    fillRect() { if (this.fillStyle.startsWith('rgb(')) bars.push(this.fillStyle); },
  };
  const canvas = {
    style: {},
    parentElement: { getBoundingClientRect: () => ({ width: 994, height: 80 }) },
    getContext: () => ctx,
    addEventListener(type, fn) { assert.ok(!events[type]); events[type] = fn; },
  };
  const layout = (...slots) => ({
    units: slots.map((slot, i) => ({ slot, uid: 'fan-' + i, led_ids: Array(8) })),
  });
  const bridge = createBridge(canvas, layout('top-1', 'top-2', 'deck-1'), {
    onSelect: uid => selected.push(uid), onHover: uid => hovered.push(uid),
  });
  bridge.frame(Array.from({ length: 24 }, (_, i) => [100 + i, 0, 0]).flat());
  const before = bars.slice();
  assert.equal(before.length, 24);
  assert.deepEqual(labels, ['ROOF', 'DECK']);

  // 12px padding, 40px per channel: gap moves from 652–662 to 332–342.
  events.pointermove({ offsetX: 335 });
  bridge.setLayout(layout('wall-1', 'deck-2', 'deck-1'));
  assert.deepEqual(labels, ['RIGHT END', 'DECK']);
  assert.deepEqual(hovered, ['fan-1', null]);
  events.click({ offsetX: 335 });
  events.pointermove({ offsetX: 658 });
  events.click({ offsetX: 658 });
  assert.deepEqual(selected, ['fan-1']);
  assert.deepEqual(bars, before);
  events.pointerleave();
  bridge.setLayout(layout('top-1', 'top-2', 'top-3'));
  assert.deepEqual(labels, ['ROOF']);
  assert.deepEqual(bars, before);
});

test('tap selects the channel under the click, not the last hovered fan', () => {
  globalThis.devicePixelRatio = 1;
  globalThis.ResizeObserver = class { observe() {} };
  const events = {};
  const selected = [];
  const canvas = {
    style: {},
    parentElement: { getBoundingClientRect: () => ({ width: 674, height: 26 }) },
    getContext: () => ({ setTransform() {}, clearRect() {}, fillRect() {} }),
    addEventListener(type, fn) { events[type] = fn; },
  };
  createBridge(canvas, {
    units: ['top-1', 'deck-1'].map((slot, i) => ({
      slot, uid: 'fan-' + i, led_ids: Array(8),
    })),
  }, { onSelect: uid => selected.push(uid) });

  events.click({ offsetX: 40 }); // touch/pen: no preceding pointermove
  assert.deepEqual(selected, ['fan-0']);
  events.pointermove({ offsetX: 40 });
  events.click({ offsetX: 550 }); // another pointer taps a different fan
  events.click({ offsetX: 337 }); // group gap
  events.click({ offsetX: 5 });   // left padding
  assert.deepEqual(selected, ['fan-0', 'fan-1']);
});
