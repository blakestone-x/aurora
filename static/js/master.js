// Coalesce slider drags, but keep writes in order even on slow connections.
// A preset must see the values selected before it, not the next slider drag.
export function masterControls(write, onError, onRecovered) {
  let fields = null;
  let retry = null;
  let timer = null;
  let pending = Promise.resolve();

  // Protect the latest slider batch per field, including time spent waiting
  // behind another write. Palette overrides have no local drag to protect.
  const queued = new Map();
  function isEditing(name) {
    return fields?.[name] != null || queued.has(name);
  }

  function change(name, value) {
    fields = { ...fields, [name]: value };
    if (timer === null) timer = setTimeout(() => flush(), 120);
  }

  function clearRetry() {
    if (!retry) return;
    retry = null;
    onRecovered?.();
  }

  function useCurrent(read) {
    const request = pending.then(async () => {
      if (!retry) return;
      await read();
      clearRetry(); // discard only the failed batch, not later edits
      return true;
    });
    pending = request.catch(() => {});
    return request;
  }

  function flush(overrides) {
    if (!fields && !overrides && !retry) return pending;
    clearTimeout(timer);
    timer = null;
    const body = { ...fields, ...overrides };
    for (const name of Object.keys(fields ?? {})) queued.set(name, body);
    fields = null;
    pending = pending.then(async () => {
      const packet = { ...retry, ...body };
      if (!Object.keys(packet).length) return;
      try {
        await write(packet);
        clearRetry();
      } catch {
        retry = packet;
        onError();
      } finally {
        for (const name of Object.keys(body)) {
          if (queued.get(name) === body) queued.delete(name);
        }
      }
    });
    return pending;
  }

  function preset(request, { saving = false, refresh } = {}) {
    pending = flush().then(async () => {
      if (saving && retry) return null; // never capture stale settings
      const response = await request();
      if (!saving && response.ok) {
        clearRetry(); // the applied look supersedes failed edits
        await refresh?.(); // stale refreshes must not overwrite a later slider edit
      }
      return response;
    }).catch(() => null);
    return pending;
  }

  return { change, flush, preset, isEditing, useCurrent };
}
