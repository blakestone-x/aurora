import assert from 'node:assert/strict';
import test from 'node:test';
import { saveLook, validPresetList } from '../static/js/presets.js';
import { masterControls } from '../static/js/master.js';

for (const [status, approve] of [[200, false], [500, false], [409, false], [409, true]]) {
  test(`save look: HTTP ${status}, approve=${approve}`, async () => {
    const calls = [];
    globalThis.window = { confirm(message) {
      assert.match(message, /Night/);
      calls.push('confirm');
      return approve;
    } };
    globalThis.fetch = async (url, options) => {
      assert.equal(url, '/api/presets');
      calls.push(JSON.parse(options.body));
      return new Response(null, { status: calls.length === 1 ? status : 200 });
    };
    const controls = masterControls(async () => calls.push('slider'), assert.fail);
    const saving = controls.preset(() => saveLook('Night'), { saving: true });
    const next = controls.flush({ brightness: 0.7 });
    const result = await saving;
    await next;
    const expected = [{ name: 'Night', createOnly: true }];
    if (status === 409) expected.push('confirm');
    if (approve) expected.push({ name: 'Night' });
    assert.deepEqual(calls, [...expected, 'slider']);
    if (status === 409 && !approve) assert.equal(result, undefined);
    else assert.equal(result.status, approve ? 200 : status);
  });
}

test('preset list accepts an empty library and rejects an incomplete receipt as a whole', () => {
  const row = { name: 'Night', effect: 'wavefront' };
  assert.equal(validPresetList([]), true);
  assert.equal(validPresetList([row, { name: 'Dawn', effect: 'image' }]), true);
  for (const invalid of [undefined, {}, [row, null], [row, row], [row, []],
                        [{ name: ' ', effect: 'image' }], [{ name: 'Dawn', effect: null }]]) {
    assert.equal(validPresetList(invalid), false);
  }
});
