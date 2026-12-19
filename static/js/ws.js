// WebSocket frame stream. Feature-detects both protocols:
//  - legacy: TEXT {"type":"frame","colors":[...],"overlay","mode"} at 30 Hz
//  - new:    BINARY Uint8 RGB (led_count*3) at 30 Hz
//            + TEXT {"type":"meta", ...} at 1 Hz / on change
const FRAME_TIMEOUT_MS = 8000;
const RECONNECT_MS = 1500;

export function connectWS(handlers) {
  let alive = false;
  let frames = 0;
  let status;

  setInterval(() => {
    handlers.onRate?.(alive ? frames : null);
    frames = 0;
  }, 1000);

  function setStatus(next) {
    if (status === next) return;
    status = next;
    handlers.onStatus?.(status);
  }

  function open() {
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${protocol}//${location.host}/ws`);
    ws.binaryType = 'arraybuffer';
    let lastFrame = performance.now();
    let closing = false;
    let watchdog = setTimeout(checkFrames, FRAME_TIMEOUT_MS);

    function waiting() {
      alive = false;
      frames = 0;
      setStatus('reconnecting');
    }

    function checkFrames() {
      const remaining = FRAME_TIMEOUT_MS - (performance.now() - lastFrame);
      if (remaining > 0) {
        watchdog = setTimeout(checkFrames, remaining);
        return;
      }
      // Mark the preview stale immediately; close/reconnect may take longer.
      closing = true;
      waiting();
      ws.close();
    }

    function receiveFrame(colors) {
      if (!colors.length || colors.length % 3 !== 0) return;
      lastFrame = performance.now();
      frames++;
      alive = true;
      handlers.onFrame?.(colors);
      setStatus('live');
    }

    waiting(); // opening the transport alone does not make the preview live
    ws.onmessage = (e) => {
      if (closing) return;
      if (e.data instanceof ArrayBuffer) {
        receiveFrame(new Uint8Array(e.data));
        return;
      }
      let msg;
      try { msg = JSON.parse(e.data); } catch { return; }
      if (msg.type === 'frame' && Array.isArray(msg.colors)) {
        receiveFrame(msg.colors);
        handlers.onOverlay?.(msg.overlay ?? null, msg.mode ?? null);
      } else if (msg.type === 'meta') {
        handlers.onMeta?.(msg);
        handlers.onOverlay?.(msg.overlay ?? null, msg.mode ?? null);
      }
    };
    ws.onclose = () => {
      clearTimeout(watchdog);
      waiting();
      setTimeout(open, RECONNECT_MS);
    };
    ws.onerror = () => ws.close();
  }
  open();
}
