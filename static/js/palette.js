// Command palette (Ctrl/Cmd-K) + keyboard shortcuts overlay (?).
// Centered monospace list-launcher: fuzzy subsequence filter, arrows + Enter,
// Esc closes, focus restored on close.

function escHTML(s) {
  return String(s).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// Each overlay has one keyboard focus target: the combobox controls its
// options with arrows, and the help box has no interactive descendants.
function keepOverlayFocus(root, target, close) {
  root.addEventListener('keydown', (e) => {
    if (root.hidden || e.key !== 'Tab' || e.defaultPrevented || e.isComposing ||
        e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey) return;
    e.preventDefault();
    target.focus({ preventScroll: true });
  });
  root.addEventListener('pointerdown', (e) => {
    if (e.target !== root) return;
    // Don't let the backdrop's default pointer focus undo restoration.
    e.preventDefault();
    close();
  });
}

export function createPalette(getActions) {
  const root = document.getElementById('palette');
  const input = document.getElementById('pal-input');
  const list = document.getElementById('pal-list');
  let all = [];
  let shown = [];
  let sel = 0;
  let prevFocus = null;

  const isOpen = () => !root.hidden;

  function open() {
    prevFocus = document.activeElement;
    all = getActions() ?? [];
    root.hidden = false;
    input.value = '';
    filter('');
    input.focus();
  }

  function close() {
    if (root.hidden) return;
    root.hidden = true;
    if (prevFocus?.focus) prevFocus.focus();
    prevFocus = null;
  }

  const toggle = () => (isOpen() ? close() : open());

  // subsequence score: lower is better; null = no match
  function score(label, q) {
    const l = label.toLowerCase();
    let li = 0, first = -1, last = -1;
    for (const ch of q) {
      li = l.indexOf(ch, li);
      if (li < 0) return null;
      if (first < 0) first = li;
      last = li;
      li++;
    }
    return first * 2 + (last - first);
  }

  function filter(q) {
    q = q.trim().toLowerCase();
    shown = !q ? all.slice()
      : all.map((a) => [score(a.label, q), a])
        .filter(([s]) => s != null)
        .sort((a, b) => a[0] - b[0])
        .map(([, a]) => a);
    sel = 0;
    render();
  }

  function render() {
    list.innerHTML = '';
    if (!shown.length) {
      const li = document.createElement('li');
      li.className = 'pal-empty';
      li.textContent = 'no matching command';
      list.appendChild(li);
      input.removeAttribute('aria-activedescendant');
      return;
    }
    shown.forEach((a, i) => {
      const li = document.createElement('li');
      li.id = `pal-opt-${i}`;
      li.setAttribute('role', 'option');
      li.setAttribute('aria-selected', i === sel ? 'true' : 'false');
      li.innerHTML = `<span>${escHTML(a.label)}</span><span class="pal-k">${escHTML(a.k ?? '')}</span>`;
      li.addEventListener('click', () => run(i));
      li.addEventListener('pointermove', () => { if (sel !== i) { sel = i; markSel(); } });
      list.appendChild(li);
    });
    markSel();
  }

  function markSel() {
    [...list.children].forEach((li, i) => {
      if (li.classList.contains('pal-empty')) return;
      li.setAttribute('aria-selected', i === sel ? 'true' : 'false');
    });
    const el = list.children[sel];
    if (el) {
      input.setAttribute('aria-activedescendant', el.id);
      el.scrollIntoView({ block: 'nearest' });
    }
  }

  function run(i) {
    const a = shown[i];
    if (!a) return;
    close();
    a.run();
  }

  input.addEventListener('input', () => filter(input.value));
  keepOverlayFocus(root, input, close);
  input.addEventListener('keydown', (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (shown.length) { sel = (sel + 1) % shown.length; markSel(); }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (shown.length) { sel = (sel - 1 + shown.length) % shown.length; markSel(); }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      run(sel);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      close();
    }
  });

  return { open, close, toggle, isOpen };
}

// ---------------------------------------------------------------- shortcuts
export function createKeysOverlay() {
  const root = document.getElementById('keys');
  const box = root.querySelector('.keys-box');
  let prevFocus = null;

  const isOpen = () => !root.hidden;

  function open() {
    prevFocus = document.activeElement;
    root.hidden = false;
    box.focus();
  }

  function close() {
    if (root.hidden) return;
    root.hidden = true;
    if (prevFocus?.focus) prevFocus.focus();
    prevFocus = null;
  }

  const toggle = () => (isOpen() ? close() : open());

  keepOverlayFocus(root, box, close);
  box.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' || e.key === '?') {
      // Once hidden, the window handler would reopen help or clear the view.
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  });

  return { open, close, toggle, isOpen };
}
