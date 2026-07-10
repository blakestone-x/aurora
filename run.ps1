# Loopback by default. To drive the wall from other devices, copy this to
# run.local.ps1 (gitignored) and set AURORA_HOST to a Tailscale/LAN IP.
# $env:AURORA_HOST = "100.x.y.z"
python -m aurora.server
