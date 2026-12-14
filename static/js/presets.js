// Ask the server, not the cached list: another tab may have saved this name.
// Keep both requests inside the same master-controls queue entry.
export async function saveLook(name) {
  const post = body => fetch('/api/presets', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const response = await post({ name, createOnly: true });
  if (response.status !== 409) return response;
  if (window.confirm(`Replace preset “${name}” with the current look?`)) {
    return post({ name });
  }
}
