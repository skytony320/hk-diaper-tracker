<#
.SYNOPSIS
    一鍵執行香港嬰兒大碼 (L碼) 貼身紙尿片格價追蹤系統
.EXAMPLE
    .\scripts\run_tracker.ps1
    .\scripts\run_tracker.ps1 -Tier 1 -DryRun
    .\scripts\run_tracker.ps1 -ExportCsv
#>
param(
    [ValidateSet("1", "2", "3", "all")]
    [string]$Tier = "all",
    [switch]$DryRun,
    [switch]$ExportCsv,
    [switch]$OpenDashboard
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Host "[Setup] 找不到 .venv，正在建立虛擬環境並安裝依賴..." -ForegroundColor Yellow
    python -m venv .venv
    & $PythonExe -m pip install --upgrade pip -q
    & $PythonExe -m pip install -r requirements.txt -q
}

$env:PYTHONIOENCODING = "utf-8"
$ArgsList = @("main.py", "--tier", $Tier)
if ($DryRun) { $ArgsList += "--dry-run" }
if ($ExportCsv) { $ArgsList += "--export-csv" }

Write-Host "[Run] 啟動 hk-diaper-tracker (Tier=$Tier)..." -ForegroundColor Cyan
& $PythonExe @ArgsList

if ($LASTEXITCODE -ne 0) {
    Write-Host "[Error] 執行失敗 (Exit Code: $LASTEXITCODE)" -ForegroundColor Red
    exit $LASTEXITCODE
}

if ($OpenDashboard) {
    Write-Host "[Dashboard] 啟動本機預覽伺服器 http://127.0.0.1:8080 ..." -ForegroundColor Green
    Start-Process "http://127.0.0.1:8080/index.html"
    & $PythonExe -m http.server 8080 --directory docs
}
