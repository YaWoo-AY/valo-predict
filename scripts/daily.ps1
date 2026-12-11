# Scheduled job for Windows Task Scheduler (see README: "Running it every day").
# Scrapes, locks predictions for upcoming matches, exports the site data and pushes it to
# GitHub, where the "Deploy site" workflow rebuilds and publishes the website.
# The backtests are refreshed when they are more than 7 days old. Each run backs up the database
# to data\backups (and to VALO_BACKUP_DIR, if set, e.g. a OneDrive folder) and ends with health
# checks; an alert makes the task end with code 2 ("Last Run Result 0x2" in Task Scheduler).
$ErrorActionPreference = "Continue"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
New-Item -ItemType Directory -Force "data\logs" | Out-Null
$log = "data\logs\daily-$(Get-Date -Format 'yyyyMMdd-HHmm').log"

# --mock-when-empty 4: between events, show 4 hypothetical matchups (badged "mock", never scored).
& "$root\.venv\Scripts\python.exe" -m valo daily --publish --backtest-every-days 7 --mock-when-empty 4 *>&1 | Tee-Object -FilePath $log
$code = $LASTEXITCODE

# Keep the last 60 logs.
Get-ChildItem "data\logs\daily-*.log" | Sort-Object Name -Descending | Select-Object -Skip 60 | Remove-Item

exit $code
