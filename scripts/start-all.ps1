# Start everything for the exhibition (docs/DEPLOYMENT.md section 5): the backend, the simulator and the Cloudflare
# tunnel, each in its own window, then print /api/health, /api/capabilities and /api/mode.
# Usage (repo root):
#   powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1            real use (.env: Supabase, Gemini, live weather)
#   powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1 -Demo      offline demo (memory, mock weather, canned)
#   ... -NoTunnel           no cloudflared (same Wi-Fi or laptop only)
#   ... -QuickTunnel        a throwaway trycloudflare.com address for the backend (single-address variant)
#   ... -TunnelName orbis   the named tunnel from docs/DEPLOYMENT.md section 2 (default)
# The simulator does not read .env, so this script passes it the SIM_* lines from .env (values are never printed).
param(
  [switch]$Demo,
  [switch]$NoTunnel,
  [switch]$QuickTunnel,
  [string]$TunnelName = "orbis",
  [int]$Port = 8000,
  [int]$SimPort = 8100
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

# SIM_* settings for the simulator, from .env (names only are shown)
$simEnv = @{}
if (Test-Path ".env") {
  foreach ($line in Get-Content ".env") {
    if ($line -match '^\s*(SIM_[A-Z_]+)\s*=\s*(.*)$' -and $Matches[1] -ne "SIM_URL" -and $Matches[1] -ne "SIM_PUBLIC_URL" -and $Matches[1] -ne "SIM_TIMEOUT_S") {
      $simEnv[$Matches[1]] = $Matches[2].Trim().Trim('"')
    }
  }
}
if (-not $simEnv.ContainsKey("SIM_BACKEND_URL")) { $simEnv["SIM_BACKEND_URL"] = "http://localhost:$Port" }
Write-Host ("Simulator settings from .env: " + (($simEnv.Keys | Sort-Object) -join ", "))
if (-not $simEnv.ContainsKey("SIM_CONTROL_TOKEN")) {
  Write-Warning "SIM_CONTROL_TOKEN is not set: anyone who can reach the simulator can change the demo world."
}

# 1 backend
$backendScript = if ($Demo) { "scripts\start-demo.ps1" } else { "scripts\start-real.ps1" }
Write-Host "Starting the backend ($backendScript) on port $Port ..."
Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $root $backendScript) -WorkingDirectory $root | Out-Null

# 2 simulator (its own settings, set only in its window)
$assign = ($simEnv.GetEnumerator() | ForEach-Object { "`$env:$($_.Key) = '$($_.Value -replace "'", "''")';" }) -join " "
$simCmd = "$assign & '$py' -m uvicorn simulator.server:app --host 0.0.0.0 --port $SimPort"
Write-Host "Starting the simulator on port $SimPort ..."
Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", $simCmd -WorkingDirectory $root | Out-Null

# 3 tunnel
if (-not $NoTunnel) {
  $cf = Get-Command cloudflared -ErrorAction SilentlyContinue
  if (-not $cf) {
    Write-Warning "cloudflared is not installed (winget install --id Cloudflare.cloudflared). Skipping the tunnel."
  } elseif ($QuickTunnel) {
    Write-Host "Starting a quick tunnel to http://localhost:$Port (the address is printed in its window) ..."
    Start-Process cloudflared -ArgumentList "tunnel", "--url", "http://localhost:$Port" | Out-Null
  } else {
    Write-Host "Starting the named tunnel '$TunnelName' ..."
    Start-Process cloudflared -ArgumentList "tunnel", "run", $TunnelName | Out-Null
  }
}

# wait for both, then report
function Wait-Up([string]$url, [int]$seconds) {
  for ($i = 0; $i -lt $seconds; $i++) {
    try { Invoke-RestMethod -Uri $url -TimeoutSec 2 | Out-Null; return $true } catch { Start-Sleep -Seconds 1 }
  }
  return $false
}
$api = "http://localhost:$Port"
if (-not (Wait-Up "$api/health" 60)) { throw "The backend did not answer at $api/health within 60 s. Look at its window." }
if (-not (Wait-Up "http://localhost:$SimPort/health" 30)) { Write-Warning "The simulator did not answer on port $SimPort. Look at its window." }

Write-Host "`n== GET /api/health =="
Invoke-RestMethod "$api/api/health" | ConvertTo-Json -Depth 4
Write-Host "`n== GET /api/capabilities =="
(Invoke-RestMethod "$api/api/capabilities").features | ConvertTo-Json -Depth 4
Write-Host "`n== GET /api/mode =="
Invoke-RestMethod "$api/api/mode" | ConvertTo-Json -Depth 4
Write-Host "`nApp: $api/   Console: $api/console/   Simulator panel: http://localhost:$SimPort/"
if (-not $Demo) { Write-Host "Check: itinerary_store must say postgres, not memory_fallback." }
