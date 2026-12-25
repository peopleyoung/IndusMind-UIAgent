# Build frontend (unless -SkipBuild) and start the production single-port server.
param(
    [switch]$SkipBuild,
    [int]$HttpPort = 8080,
    [int]$WsPort = 8765,
    [int]$TcpPort = 5000
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not $SkipBuild) {
    Push-Location frontend
    try {
        if (-not (Test-Path "node_modules")) { npm ci }
        npm run build
    } finally {
        Pop-Location
    }
}

$env:PYTHONIOENCODING = "utf-8"
python backend/main.py --http-port $HttpPort --ws-port $WsPort --tcp-port $TcpPort
