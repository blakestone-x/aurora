// Toasts: bottom-right, monospace, hairline border, auto-dismiss 3s, max 3.
// A `key` coalesces repeats (e.g. arrow-key layout saves) into one toast.
const LIFE_MS = 3000;
const MAX = 3;
const live = new Map(); // key -> { el, timer }

export function toast(msg, kind = 'info', key = null) {
  const box = document.getElementById('toasts');
  if (!box) return;
  if (key && live.has(key)) {
    const t = live.get(key);
    if (t.el.isConnected) {
      t.el.textContent = msg;
      t.el.className = `toast ${kind}`;
      clearTimeout(t.timer);
      t.timer = setTimeout(() => dismiss(key, t.el), LIFE_MS);
      return;
    }
    live.delete(key);
  }
  while (box.children.length >= MAX) box.firstElementChild.remove();
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = msg;
  box.appendChild(el);
  const timer = setTimeout(() => dismiss(key, el), LIFE_MS);
  if (key) live.set(key, { el, timer });
}

function dismiss(key, el) {
  if (key) live.delete(key);
  el.classList.add('out');
  setTimeout(() => el.remove(), 260);
}
