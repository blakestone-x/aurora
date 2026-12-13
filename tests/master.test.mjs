// Run with Node 22.7+: node --test tests/master.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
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
