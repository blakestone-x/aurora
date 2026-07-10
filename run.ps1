# Loopback by default. To drive the wall from other devices, copy this to
# run.local.ps1 (gitignored) and set AURORA_HOST to a LAN/VPN IP.
# $env:AURORA_HOST = "192.168.1.50"
python -m aurora.server
