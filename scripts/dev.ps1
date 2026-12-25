# Start backend (8080 / 8765 / 5000) and Vite dev server (5173, proxying /api and /ws).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$env:PYTHONIOENCODING = "utf-8"
$backend = Start-Process -FilePath "python" -ArgumentList "backend/main.py" -WorkingDirectory $Root -PassThru
try {
    Start-Sleep -Seconds 2
    Push-Location frontend
    try {
        if (-not (Test-Path "node_modules")) { npm ci }
        npm run dev
    } finally {
        Pop-Location
    }
} finally {
    if ($backend -and -not $backend.HasExited) {
        Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue
    }
}
