// WebSocket frame stream. Feature-detects both protocols:
//  - legacy: TEXT {"type":"frame","colors":[...],"overlay","mode"} at 30 Hz
//  - new:    BINARY Uint8 RGB (led_count*3) at 30 Hz
//            + TEXT {"type":"meta", ...} at 1 Hz / on change
export function connectWS(handlers) {
  let alive = false;
  let frames = 0;
  let rate = 0;

  setInterval(() => { rate = frames; frames = 0; handlers.onRate?.(alive ? rate : null); }, 1000);

  function open() {
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${protocol}//${location.host}/ws`);
    ws.binaryType = 'arraybuffer';
    ws.onopen = () => { alive = true; handlers.onStatus?.('live'); };
    ws.onmessage = (e) => {
      if (e.data instanceof ArrayBuffer) {
        frames++;
        handlers.onFrame?.(new Uint8Array(e.data));
        return;
      }
      let msg;
      try { msg = JSON.parse(e.data); } catch { return; }
      if (msg.type === 'frame' && Array.isArray(msg.colors)) {
        frames++;
        handlers.onFrame?.(msg.colors);
        handlers.onOverlay?.(msg.overlay ?? null, msg.mode ?? null);
      } else if (msg.type === 'meta') {
        handlers.onMeta?.(msg);
        handlers.onOverlay?.(msg.overlay ?? null, msg.mode ?? null);
      }
    };
    ws.onclose = () => {
      alive = false;
      handlers.onStatus?.('reconnecting');
      setTimeout(open, 1500);
    };
    ws.onerror = () => ws.close();
  }
  open();
}
