<#
.SYNOPSIS
  Stricter network test for KPI Intelligence (Windows). Run in an ADMINISTRATOR PowerShell.

.DESCRIPTION
  1. Adds Windows Firewall rules that BLOCK ALL OUTBOUND traffic for this app's programs.
  2. Launches the built app, waits, and records every connection its process tree attempts.
  3. Checks the app still works (backend ready, UI healthy) with the internet cut off.
  4. Removes the firewall rules again, even if the test fails or you press Ctrl+C.

  Loopback traffic (127.0.0.1 / ::1) is not filtered by Windows Firewall, so the app's own
  frontend-to-backend traffic keeps working. A pass means: the product needs no internet.

  -BlockWebView2  Also blocks msedgewebview2.exe. WARNING: that program is shared by EVERY
                  WebView2 app on this PC (Teams, Lenovo Vantage, Outlook, ...). They lose
                  internet access while the test runs (about 2 minutes) and get it back
                  when the rules are removed. Without this switch the test shows what the
                  Microsoft runtime does, with it the test proves it can be blocked.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\strict-network-test.ps1
  powershell -ExecutionPolicy Bypass -File scripts\strict-network-test.ps1 -BlockWebView2
#>
param(
  [switch]$BlockWebView2,
  [int]$Seconds = 60,
  [string]$Exe = (Join-Path $PSScriptRoot '..\src-tauri\target\debug\kpi-intelligence.exe')
)

$ErrorActionPreference = 'Stop'
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw 'Run this script from an Administrator PowerShell (it creates firewall rules).' }
$Exe = (Resolve-Path $Exe).Path
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$tag = 'KPI-StrictNetTest'

# Programs to block: the shell, and every python.exe the backend can run as
# (the venv launcher plus the real interpreter that uv installed).
$programs = @($Exe)
$venvPy = Join-Path $repo 'backend\.venv\Scripts\python.exe'
if (Test-Path $venvPy) { $programs += $venvPy }
$cfg = Join-Path $repo 'backend\.venv\pyvenv.cfg'
if (Test-Path $cfg) {
  $home_ = (Select-String -Path $cfg -Pattern '^home\s*=\s*(.+)$').Matches.Groups[1].Value.Trim()
  $base = Join-Path $home_ 'python.exe'
  if (Test-Path $base) { $programs += $base }
}
if ($BlockWebView2) {
  $wv = Get-ChildItem 'C:\Program Files (x86)\Microsoft\EdgeWebView\Application' -Recurse -Filter msedgewebview2.exe -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($wv) { $programs += $wv.FullName } else { Write-Warning 'msedgewebview2.exe not found; skipping its rule.' }
}

function Remove-Rules { Get-NetFirewallRule -DisplayName "$tag*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule }

Remove-Rules
$pass = $true
try {
  foreach ($p in ($programs | Select-Object -Unique)) {
    [void](New-NetFirewallRule -DisplayName "$tag $(Split-Path $p -Leaf)" -Direction Outbound -Action Block -Program $p -Profile Any)
    Write-Host "BLOCKED outbound: $p"
  }

  Get-Process kpi-intelligence -ErrorAction SilentlyContinue | Stop-Process -Force
  $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = '--remote-debugging-port=9333'
  $app = Start-Process -FilePath $Exe -PassThru
  Write-Host "Launched app (pid $($app.Id)); observing for $Seconds s..."

  $seen = New-Object System.Collections.Generic.HashSet[string]
  $end = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $end) {
    $all = Get-CimInstance Win32_Process
    $ids = New-Object System.Collections.Generic.HashSet[int]
    $walk = { param($p) foreach ($c in ($all | Where-Object { $_.ParentProcessId -eq $p })) { if ($ids.Add([int]$c.ProcessId)) { & $walk $c.ProcessId } } }
    [void]$ids.Add($app.Id); & $walk $app.Id
    foreach ($c in (Get-NetTCPConnection -ErrorAction SilentlyContinue | Where-Object { $ids.Contains([int]$_.OwningProcess) -and $_.RemoteAddress -notin '127.0.0.1','::1','0.0.0.0','::' -and $_.State -ne 'Listen' })) {
      [void]$seen.Add(("{0} -> {1}:{2} [{3}]" -f (Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue).ProcessName, $c.RemoteAddress, $c.RemotePort, $c.State))
    }
    Start-Sleep -Milliseconds 500
  }

  Write-Host "`n=== Non-loopback connection attempts by the app's processes ==="
  if ($seen.Count -eq 0) { Write-Host 'none' } else { $seen | Sort-Object | ForEach-Object { Write-Host $_ } }
  # 'Established' to a remote address means traffic got out. SynSent/other means blocked.
  $leaks = @($seen | Where-Object { $_ -match '\[Established\]' })

  # Is the app still fully working with the internet cut off?
  $log = Get-Content "$env:APPDATA\com.intek.kpiintelligence\logs\shell.log" -ErrorAction SilentlyContinue
  $ready = [bool]($log | Select-String 'backend_ready' | Select-Object -Last 1)
  $uiText = ''
  $node = Get-Command node -ErrorAction SilentlyContinue
  if ($node) {
    $probe = Join-Path $PSScriptRoot 'ui-probe.mjs'
    $uiText = & node $probe 2>&1 | Out-String
  }
  $healthy = $uiText -match 'Backend: healthy'
  Write-Host "`n=== Does the app still work with the internet blocked? ==="
  Write-Host "backend started and reported ready : $ready"
  if ($node) { Write-Host "UI shows 'Backend: healthy'         : $healthy" } else { Write-Host 'UI check skipped (node not on PATH)' }

  Write-Host "`n=== RESULT ==="
  if ($leaks.Count -eq 0) { Write-Host 'PASS: no traffic left the machine from the app (all attempts blocked or none made).' -ForegroundColor Green }
  else { $pass = $false; Write-Host "FAIL: $($leaks.Count) connection(s) were Established to a non-loopback address:" -ForegroundColor Red; $leaks | ForEach-Object { Write-Host "  $_" } }
  if (-not $ready) { $pass = $false; Write-Host 'FAIL: the app did not start without internet access.' -ForegroundColor Red }
  if ($node -and -not $healthy) { $pass = $false; Write-Host 'FAIL: the UI did not show a healthy backend.' -ForegroundColor Red }
  if (-not $BlockWebView2) { Write-Host "`nNote: without -BlockWebView2 the Microsoft WebView2 runtime is allowed out, so Established connections from msedgewebview2 are expected (see docs/decisions.md)." -ForegroundColor Yellow }
}
finally {
  Get-Process kpi-intelligence -ErrorAction SilentlyContinue | Stop-Process -Force
  Start-Sleep -Seconds 2
  Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*-m app*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Remove-Rules
  $left = @(Get-NetFirewallRule -DisplayName "$tag*" -ErrorAction SilentlyContinue).Count
  Write-Host "`nFirewall rules removed (remaining: $left). App and backend processes stopped."
}
if (-not $pass) { exit 1 }
