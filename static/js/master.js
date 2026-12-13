// Coalesce slider drags, but keep writes in order even on slow connections.
// A preset must see the values selected before it, not the next slider drag.
export function masterControls(write, onError) {
  let fields = null;
  let retry = null;
  let timer = null;
  let pending = Promise.resolve();

  function change(name, value) {
    fields = { ...fields, [name]: value };
    if (timer === null) timer = setTimeout(() => flush(), 120);
  }

  function flush(overrides) {
    if (!fields && !overrides && !retry) return pending;
    clearTimeout(timer);
    timer = null;
    const body = { ...fields, ...overrides };
    fields = null;
    pending = pending.then(async () => {
      const packet = { ...retry, ...body };
      if (!Object.keys(packet).length) return;
      try {
        await write(packet);
        retry = null;
      } catch {
        retry = packet;
        onError();
      }
    });
    return pending;
  }

  function preset(request, { saving = false, refresh } = {}) {
    pending = flush().then(async () => {
      if (saving && retry) return null; // never capture stale settings
      const response = await request();
      if (!saving && response.ok) {
        retry = null; // the applied look supersedes failed edits
        await refresh?.(); // stale refreshes must not overwrite a later slider edit
      }
      return response;
    }).catch(() => null);
    return pending;
  }

  return { change, flush, preset };
}
