// Catch failures that prevent the console from reaching its HTTP retry loop.
import('./app.js').catch((error) => {
  console.error('Aurora startup failed:', error);
  document.getElementById('shell').inert = true;
  document.getElementById('startup').hidden = false;
  document.getElementById('startup-status').textContent =
    error?.name === 'AuroraRendererError'
      ? 'Could not start the 3D preview. Check that WebGL is available in your browser, then reload.'
      : 'Could not start Aurora. Reload the console to try again.';
  const reload = document.getElementById('startup-retry');
  reload.textContent = 'Reload console';
  reload.hidden = false;
  reload.disabled = false;
  reload.onclick = () => location.reload();
  reload.focus();
});
