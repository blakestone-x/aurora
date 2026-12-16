// Run with Node 22.7+: node --test tests/master.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { renderMaster, updateMaster } from '../static/js/ui.js';
import { masterControls } from '../static/js/master.js';

test('immediate save sees merged slider values, and the next drag stays after it', async () => {
  const order = [];
  const master = masterControls(body => order.push(body), assert.fail);
  master.change('brightness', 0.1);
  master.change('brightness', 0.25);
  master.change('gamma', 1.7);
  const saved = master.preset(() => order.push('save'), { saving: true });
  master.change('gamma', 2);
  await master.flush({ brightness: 0.6 });
  await saved;
  assert.deepEqual(order, [{ brightness: 0.25, gamma: 1.7 }, 'save', { gamma: 2, brightness: 0.6 }]);
});

test('apply waits for an in-flight master request', async () => {
  const { promise, resolve } = Promise.withResolvers();
  const order = [];
  const master = masterControls(async () => {
    await promise;
    order.push('posted');
  }, assert.fail);
  master.change('brightness', 0.8);
  master.flush();
  const applied = master.preset(() => order.push('apply'));
  await Promise.resolve();
  assert.deepEqual(order, []);
  resolve();
  await applied;
  assert.deepEqual(order, ['posted', 'apply']);
});

test('failed slider request blocks stale saves without poisoning the next edit', async () => {
  let errors = 0;
  const master = masterControls(async body => {
    if (body.gamma === 1.2) throw new Error('offline');
  }, () => { errors++; });
  master.change('gamma', 1.2);
  const save = () => master.preset(() => 'saved', { saving: true });
  assert.equal(await save(), null);
  assert.equal(await save(), null);
  assert.equal(errors, 2);
  master.change('gamma', 1.5);
  assert.equal(await save(), 'saved');
});

test('save retries a failed change without needing a second drag', async () => {
  const packets = [];
  const master = masterControls(async body => {
    packets.push(body);
    if (packets.length === 1) throw new Error('offline');
  }, () => {});
  master.change('brightness', 0.3);
  const save = () => master.preset(() => 'saved', { saving: true });
  assert.equal(await save(), null);
  assert.equal(await save(), 'saved');
  assert.deepEqual(packets, [{ brightness: 0.3 }, { brightness: 0.3 }]);
});

test('a failed preset does not block later slider edits', async () => {
  const writes = [];
  const master = masterControls(body => writes.push(body), assert.fail);
  assert.equal(await master.preset(async () => { throw new Error('offline'); }), null);
  await master.flush({ brightness: 0.2 });
  assert.deepEqual(writes, [{ brightness: 0.2 }]);
});

test('a later slider update waits for the preset state refresh', async () => {
  const order = [];
  const master = masterControls(() => order.push('edit'), assert.fail);
  const refresh = async () => { await Promise.resolve(); order.push('refresh'); };
  master.preset(() => ({ ok: true }), { refresh });
  await master.flush({ brightness: 0.15 });
  assert.deepEqual(order, ['refresh', 'edit']);
});

test('idle focused master sliders follow remote changes without interrupting local edits', async () => {
  globalThis.window = new EventTarget();
  const inputs = [], outputs = [];
  globalThis.document = {
    querySelector: () => ({ appendChild() {} }),
    createElement(tag) {
      const el = Object.assign(new EventTarget(), {
        setAttribute(k, v) { this[k] = v; }, append() {},
      });
      if (tag === 'input') inputs.push(el);
      if (tag === 'output') outputs.push(el);
      return el;
    },
  };
  const slow = Promise.withResolvers();
  const master = masterControls(() => slow.promise, assert.fail);
  renderMaster({ brightness: 1, gamma: 1 }, master.change, master.isEditing);
  const [brightness, gamma] = inputs;
  document.activeElement = brightness;
  updateMaster({ brightness: 0.4 });
  assert.equal(outputs[0].textContent, '40 %');
  assert.equal(brightness['aria-valuetext'], '40 %');

  brightness.onpointerdown();
  updateMaster({ brightness: 0.9 });
  assert.equal(Number(brightness.value), 0.4);
  window.dispatchEvent(new Event('pointerup'));
  updateMaster({ brightness: 0.6 });
  assert.equal(outputs[0].textContent, '60 %', 'release outside the slider keeps focus but ends drag');
  brightness.onpointerdown();
  brightness.value = '0.25';
  brightness.dispatchEvent(new Event('input'));
  window.dispatchEvent(new Event('pointerup'));
  document.activeElement = gamma;
  updateMaster({ brightness: 0.9, gamma: 1.5 });
  assert.equal(outputs[0].textContent, '25 %', 'protected during throttle');
  assert.equal(gamma['aria-valuetext'], 'γ 1.50');
  const write = master.flush();
  await Promise.resolve();
  updateMaster({ brightness: 0.9 });
  assert.equal(outputs[0].textContent, '25 %', 'protected during write');
  slow.resolve();
  await write;
  updateMaster({ brightness: 0.7 });
  assert.equal(outputs[0].textContent, '70 %');
});

test('finishing an older batch cannot release a newer drag of the same slider', async () => {
  const first = Promise.withResolvers();
  const second = Promise.withResolvers();
  const master = masterControls(body => body.gamma === 1 ? first.promise : second.promise, () => {});
  master.change('gamma', 1);
  const old = master.flush();
  master.change('gamma', 2);
  const latest = master.flush();
  first.resolve();
  await old;
  assert.equal(master.isEditing('gamma'), true);
  second.reject(new Error('offline'));
  await latest;
  assert.equal(master.isEditing('gamma'), false, 'failed writes must not freeze live updates');
});
