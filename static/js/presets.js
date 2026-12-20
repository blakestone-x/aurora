// Validate the whole receipt before rendering any actionable rows. The list
// view only consumes name and effect; settings are applied by the server.
export function validPresetList(rows) {
  if (!Array.isArray(rows)) return false;
  const names = new Set();
  for (const row of rows) {
    if (!row || typeof row !== 'object' || Array.isArray(row)
        || typeof row.name !== 'string' || !row.name.trim()
        || typeof row.effect !== 'string' || names.has(row.name)) return false;
    names.add(row.name);
  }
  return true;
}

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
