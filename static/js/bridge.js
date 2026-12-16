// Meter bridge: all LED channels rendered live on ONE canvas at stream rate.
// Mixing-console posture: hairlines, precision, no glow. Channels run left to
// right in engine order (= layout unit order) with hairline group separators.
const GROUP_LABELS = { top: 'ROOF', deck: 'DECK', wall: 'RIGHT END', pump: 'PUMP' };

const C_FAINT = '#3f4854'; // dark-channel baseline stub
const C_HAIR = '#262e3a';  // separators / baseline
const C_LABEL = '#6b7686'; // group labels
const C_ACCENT = '#55e6c8';

export function createBridge(canvas, layout, { onHover, onSelect } = {}) {
  const ctx = canvas.getContext('2d');

  // ---- channel map (layout unit order == engine frame order) ----
  const groups = []; // { label, start, count }
  const units = [];  // { uid, start, count }
  let channels = 0;
  function setLayout(next) {
    // Calibration can split or merge groups without changing engine order.
    groups.length = units.length = 0;
    let idx = 0;
    let cur = null;
    for (const u of next.units) {
      const label = GROUP_LABELS[u.slot.split('-')[0]] ?? u.slot.toUpperCase();
      if (!cur || cur.label !== label) groups.push(cur = { label, start: idx, count: 0 });
      units.push({ uid: u.uid, start: idx, count: u.led_ids.length });
      cur.count += u.led_ids.length;
      idx += u.led_ids.length;
    }
    channels = idx;
    if (spans) refresh();
  }

  let latest = null;    // Uint8Array | number[]
  let pointerX = null;
  let hoverUid = null;  // pointer over the bridge itself
  let extUid = null;    // hover mirrored from tree / 3D
  let cssW = 2, cssH = 2, dpr = 1;
  let spans = null;     // { slot, gap, x: [channel -> css x] }

  function setSize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    cssW = Math.max(2, rect.width);
    cssH = Math.max(2, rect.height);
    dpr = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssH * dpr);
    refresh();
  }

  function refresh() {
    const padX = 12;
    const gap = cssW >= 900 ? 10 : cssW >= 560 ? 6 : 3;
    const inner = Math.max(channels, cssW - padX * 2 - gap * (groups.length - 1));
    const slot = inner / channels;
    spans = { padX, gap, slot, x: [] };
    let x = padX;
    let gi = 0;
    for (let i = 0; i < channels; i++) {
      if (gi + 1 < groups.length && i === groups[gi + 1].start) { x += gap; gi++; }
      spans.x.push(x);
      x += slot;
    }
    if (pointerX != null) updateHover(pointerX);
    draw();
  }

  function unitSpan(u) {
    const x0 = spans.x[u.start];
    const x1 = spans.x[u.start + u.count - 1] + spans.slot;
    return [x0, x1];
  }

  function draw() {
    if (!spans) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);

    const labelH = cssH < 44 ? 0 : 14;
    const top = labelH + 3;
    const bottom = cssH - 5;
    const meterH = bottom - top;
    const barW = Math.max(1, Math.floor(spans.slot * 0.62));

    // group labels + hairline separators
    ctx.textBaseline = 'top';
    ctx.font = '600 9px ui-monospace, "Cascadia Mono", Consolas, monospace';
    try { ctx.letterSpacing = '1.4px'; } catch { /* older canvas */ }
    for (let g = 0; g < groups.length; g++) {
      const grp = groups[g];
      const gx0 = spans.x[grp.start];
      const gx1 = spans.x[grp.start + grp.count - 1] + spans.slot;
      if (g > 0) {
        ctx.fillStyle = C_HAIR;
        ctx.fillRect(Math.round(gx0 - spans.gap / 2), 2, 1, cssH - 4);
      }
      if (labelH) {
        const tw = ctx.measureText(grp.label).width;
        if (tw < gx1 - gx0 - 4) {
          ctx.fillStyle = C_LABEL;
          ctx.fillText(grp.label, Math.round(gx0), 2);
        }
      }
      // per-group baseline hairline
      ctx.fillStyle = C_HAIR;
      ctx.fillRect(Math.round(gx0), bottom, Math.round(gx1 - gx0 - Math.max(0, spans.slot - barW)), 1);
    }

    // channel bars
    const n = latest ? Math.min(channels, Math.floor(latest.length / 3)) : 0;
    for (let i = 0; i < channels; i++) {
      const x = Math.round(spans.x[i]);
      let r = 0, g = 0, b = 0;
      if (i < n) { r = latest[i * 3]; g = latest[i * 3 + 1]; b = latest[i * 3 + 2]; }
      const lum = Math.max(r, g, b) / 255;
      const h = Math.round(lum * meterH);
      if (h <= 1) {
        ctx.fillStyle = C_FAINT;          // monochrome stub when dark
        ctx.fillRect(x, bottom - 2, barW, 2);
      } else {
        ctx.fillStyle = `rgb(${r},${g},${b})`;
        ctx.fillRect(x, bottom - h, barW, h);
      }
    }

    // hovered unit: accent underline (bridge hover or mirrored hover)
    const uid = hoverUid ?? extUid;
    if (uid) {
      const u = units.find((e) => e.uid === uid);
      if (u) {
        const [x0, x1] = unitSpan(u);
        ctx.fillStyle = C_ACCENT;
        ctx.fillRect(Math.round(x0), bottom + 2, Math.round(x1 - x0 - Math.max(0, spans.slot - barW)), 1);
        if (labelH) {
          const tw = ctx.measureText(uid).width;
          if (tw < x1 - x0) ctx.fillText(uid, Math.round(x1 - tw), 2);
        }
      }
    }
  }

  function unitAt(px) {
    for (const u of units) {
      const [x0, x1] = unitSpan(u);
      if (px >= x0 && px < x1) return u.uid;
    }
    return null;
  }

  function updateHover(x) {
    pointerX = x;
    const uid = unitAt(x);
    if (uid !== hoverUid) {
      hoverUid = uid;
      canvas.style.cursor = uid ? 'pointer' : '';
      onHover?.(uid);
      return true;
    }
  }
  canvas.addEventListener('pointermove', (e) => {
    if (updateHover(e.offsetX)) draw();
  });
  canvas.addEventListener('pointerleave', () => {
    pointerX = null;
    if (hoverUid) {
      hoverUid = null;
      canvas.style.cursor = '';
      onHover?.(null);
      draw();
    }
  });
  canvas.addEventListener('click', (e) => {
    // A tap may have no pointermove, or the hover may belong to another pointer.
    const uid = unitAt(e.offsetX);
    if (uid) onSelect?.(uid);
  });

  setLayout(layout);
  new ResizeObserver(setSize).observe(canvas.parentElement);
  setSize();

  return {
    frame(colors) { latest = colors; draw(); },
    setHover(uid) { if (uid !== extUid) { extUid = uid; draw(); } },
    resize: setSize,
    setLayout,
    get channels() { return channels; },
  };
}
