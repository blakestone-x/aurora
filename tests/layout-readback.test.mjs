import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const source = readFileSync(new URL('../static/js/layout-readback.js', import.meta.url), 'utf8');
const { layoutReadbacks } = await import('data:text/javascript,' + encodeURIComponent(source));
const receipt = (revision, epoch = 'first') => ({ epoch, revision });

test('uses server revision, not GET start/finish or edit intent order', () => {
  const state = layoutReadbacks();
  assert.equal(state.observe(receipt(0)), 'accept');
  // Newer response reached the console before earlier revision.
  assert.equal(state.observe(receipt(2)), 'accept');
  assert.equal(state.observe(receipt(1)), 'older');
  // The earlier intent's POST can really commit later; its newer revision wins.
  assert.equal(state.observe(receipt(3)), 'accept');
  assert.equal(state.observe(receipt(3)), 'accept');
});

test('a detected new epoch cannot be unlocked by a delayed old response', () => {
  const state = layoutReadbacks();
  assert.equal(state.observe(receipt(8)), 'accept');
  assert.equal(state.observe(receipt(0, 'second')), 'restarted');
  assert.equal(state.observe(receipt(9)), 'restart');
  assert.equal(state.observe(receipt(1, 'second')), 'restart');
  const reloadedPage = layoutReadbacks();
  assert.equal(reloadedPage.observe(receipt(0, 'second')), 'accept');
  assert.throws(() => reloadedPage.observe({ epoch: 'second', revision: 1.5 }));
  assert.throws(() => reloadedPage.observe(undefined));
  assert.equal(reloadedPage.observe(receipt(2, 'second')), 'accept');
});
