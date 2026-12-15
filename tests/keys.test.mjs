// Run with Node 22.7+: node --test tests/keys.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { createKeysOverlay } from '../static/js/palette.js';

test('closing keyboard help consumes only its own shortcuts and restores focus', () => {
  const box = new EventTarget();
  const root = new EventTarget();
  root.hidden = true;
  root.querySelector = () => box;
  const previous = { focus() { document.activeElement = this; } };
  box.focus = previous.focus;
  globalThis.document = { activeElement: previous, getElementById: () => root };
  const keys = createKeysOverlay();

  function press(key) {
    const event = new Event('keydown', { bubbles: true, cancelable: true });
    event.key = key;
    box.dispatchEvent(event);
    return event;
  }

  for (const key of ['?', 'Escape']) {
    keys.open();
    assert.equal(document.activeElement, box);
    assert.equal(press('k').cancelBubble, false); // allow global Ctrl/Cmd-K
    assert.equal(keys.isOpen(), true);
    const close = press(key);
    assert.equal(keys.isOpen(), false);
    assert.equal(document.activeElement, previous);
    assert.equal(close.defaultPrevented, true);
    assert.equal(close.cancelBubble, true, key + ' must not reach the window shortcut handler');
  }
});
