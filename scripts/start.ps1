param(
    [ValidateRange(1024,65535)][int]$Port = 8000,
    [switch]$SkipBuild, [string]$DmUrlFile, [switch]$LegacySQLite,
    [switch]$Offline = ($env:HANGZHI_OFFLINE -eq 'true'),
    [switch]$AutoImprove = ($env:HANGZHI_AUTO_IMPROVE -eq 'true'),
    [switch]$QuestionPublicEgress = ($env:HANGZHI_QUESTION_PUBLIC_EGRESS -eq 'true'),
    [switch]$DeepSeek, [switch]$BuildIfNeeded,
    [ValidateSet('auto','intranet','deepseek')][string]$ModelRoute
)
$ErrorActionPreference = 'Stop'
$initialDirectory = Get-Location
$projectRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'platform_processes.ps1')
$localDirectory = Join-Path $projectRoot '.local'
New-Item -ItemType Directory -Path $localDirectory -Force | Out-Null
$pythonExecutable = Get-PlatformPython -Root $projectRoot
if (-not (Test-Path -LiteralPath $pythonExecutable)) {
    throw 'Python environment is missing. Provision locked dependencies offline before starting the platform.'
}
# The launcher runs in the caller's shell. Restore its environment even on failure.
$originalEnvironment = [Environment]::GetEnvironmentVariables('Process')
if ($DeepSeek) { $ModelRoute = 'deepseek' }
$DeepSeek = $ModelRoute -eq 'deepseek'
try {
Set-Location -LiteralPath $projectRoot
# Read .env as data, never as executable PowerShell. Capture JSON privately.
# Python literals use single quotes so Windows PowerShell 5.1 preserves them.
$envFile = Join-Path $projectRoot '.env'
if ($env:PYTHON_DOTENV_DISABLED -notin @('1','true') -and (Test-Path -LiteralPath $envFile)) {
    $envJson = & $pythonExecutable -c 'import json; from dotenv import dotenv_values; print(json.dumps(dotenv_values(''.env'', interpolate=False, encoding=''utf-8-sig'')))'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot load .env; verify the locked Python environment.' }
    $envValues = $envJson | ConvertFrom-Json
    foreach ($entry in $envValues.PSObject.Properties) {
        # Skip the old Qwen template's window, preserving an explicit process limit.
        if ($DeepSeek -and $envValues.HANGZHI_UPSTREAM_MODEL_URL -and $entry.Name -eq 'HANGZHI_CONTEXT_TOKENS' -and $entry.Value -eq '32768') { continue }
        if ($DeepSeek -and $entry.Name -like 'HANGZHI_UPSTREAM_*') { continue }
        if ($null -ne $entry.Value -and -not $originalEnvironment.Contains($entry.Name)) { [Environment]::SetEnvironmentVariable($entry.Name, [string]$entry.Value, 'Process') }
    }
    Remove-Variable envJson, envValues, entry -ErrorAction SilentlyContinue
}
if ($ModelRoute) { $env:HANGZHI_MODEL_ROUTE = $ModelRoute }
if (-not $env:HANGZHI_MODEL_ROUTE) { $env:HANGZHI_MODEL_ROUTE = 'auto' }
if ($DeepSeek) {
    # The launcher already loaded the other .env settings. Avoid reloading the
    # old intranet credentials in either of the Python child processes.
    $env:PYTHON_DOTENV_DISABLED = '1'
    Get-ChildItem Env:HANGZHI_UPSTREAM_* | ForEach-Object { Remove-Item -LiteralPath $_.PSPath }
    $env:HANGZHI_MODEL_ID = 'deepseek-flash'
    if (-not $env:DEEPSEEK_API_KEY_ZX) {
        $env:DEEPSEEK_API_KEY_ZX = [Environment]::GetEnvironmentVariable('DEEPSEEK_API_KEY_ZX', 'User')
    }
    if (-not $env:DEEPSEEK_API_KEY_ZX) {
        $env:DEEPSEEK_API_KEY_ZX = $env:DEEPSEEK_API_KEY
    }
}
if (-not $PSBoundParameters.ContainsKey('Offline')) { $Offline = $env:HANGZHI_OFFLINE -eq 'true' }
if (-not $PSBoundParameters.ContainsKey('AutoImprove')) { $AutoImprove = $env:HANGZHI_AUTO_IMPROVE -eq 'true' }
if (-not $PSBoundParameters.ContainsKey('QuestionPublicEgress')) { $QuestionPublicEgress = $env:HANGZHI_QUESTION_PUBLIC_EGRESS -eq 'true' }
$dataDirectory = if ($env:WORKBENCH_DATA_DIR) { [IO.Path]::GetFullPath($env:WORKBENCH_DATA_DIR) } else { $localDirectory }
$dmPointer = Join-Path $localDirectory 'dm-url-file.txt'
$legacyDsn = Join-Path $localDirectory 'dm-dsn.txt'
if (-not $LegacySQLite -and -not $DmUrlFile -and -not $env:HANGZHI_DATABASE_URL) {
    if (Test-Path -LiteralPath $dmPointer) {
        $saved = ([string](Get-Content -LiteralPath $dmPointer -Raw -Encoding UTF8)).Trim()
        if (-not $saved) { throw 'DM8 configuration is empty. Check .local/dm-url-file.txt.' }
        if ($saved -match '^dm(\+dmPython)?://') { $env:HANGZHI_DATABASE_URL = $saved }
        else { $DmUrlFile = $saved }
        Remove-Variable saved
    } elseif (Test-Path -LiteralPath $legacyDsn) { $DmUrlFile = $legacyDsn }
    elseif ($env:HANGZHI_REQUIRE_DM -ne 'true') {
        Write-Output 'Local setup: no DM8 configuration found. Using SQLite in the runtime directory.'
        $LegacySQLite = $true
    }
}
if (-not $LegacySQLite -and -not $DmUrlFile -and $env:HANGZHI_REQUIRE_DM -ne 'true' -and $env:HANGZHI_DATABASE_URL -match '^sqlite:///') {
    $env:HANGZHI_REQUIRE_DM = 'false'
} elseif ($LegacySQLite) {
    if ($DmUrlFile) { throw 'Choose either DM8 or explicit legacy SQLite maintenance.' }
    $env:HANGZHI_REQUIRE_DM = 'false'
    $env:HANGZHI_DATABASE_URL = "sqlite:///" + ((Join-Path $dataDirectory 'platform-v2.sqlite3').Replace('\','/'))
} else {
    if ($DmUrlFile) {
        if (-not (Test-Path -LiteralPath $DmUrlFile -PathType Leaf)) { throw 'DM8 connection file missing. Check .local/dm-url-file.txt or -DmUrlFile.' }
        $env:HANGZHI_DATABASE_URL = (Get-Content -LiteralPath $DmUrlFile -Raw -Encoding UTF8).Trim()
    }
    if (-not $env:HANGZHI_DATABASE_URL -or $env:HANGZHI_DATABASE_URL -notmatch '^dm(\+dmPython)?://') { throw 'DM8 connection missing. Supply -DmUrlFile with a private DM URL (see docs/DAMENG.md).' }
    $env:HANGZHI_REQUIRE_DM = 'true'
    & $pythonExecutable -c 'import dmPython, dmSQLAlchemy'
    if ($LASTEXITCODE -ne 0) { throw 'Provision the locked dameng driver extra before starting.' }
    if ($env:HANGZHI_DATABASE_URL -match '@127\.0\.0\.1:15286(/|\?|$)' -and
        ($env:HANGZHI_DM_HOME -or (Test-Path -LiteralPath (Join-Path $localDirectory 'dameng-dev/database/HZDMDEV/dm.ini')))) {
        & (Join-Path $PSScriptRoot 'start_dm8_dev.ps1')
    }
}
$env:HANGZHI_OFFLINE = if ($Offline) { 'true' } else { 'false' }
$autoPolicy = Join-Path $localDirectory 'auto-improve.txt'
if (-not $PSBoundParameters.ContainsKey('AutoImprove') -and -not $env:HANGZHI_AUTO_IMPROVE -and (Test-Path -LiteralPath $autoPolicy)) {
    $choice = (Get-Content -LiteralPath $autoPolicy -Raw).Trim()
    if ($choice -notin @('true','false')) { Write-Warning 'Ignoring invalid automatic improvement policy; disabled.' }
    $AutoImprove = $choice -eq 'true'
}
$env:HANGZHI_AUTO_IMPROVE = if ($AutoImprove) { 'true' } else { 'false' }
$questionPolicy = Join-Path $localDirectory 'question-public-egress.txt'
if (-not $PSBoundParameters.ContainsKey('QuestionPublicEgress') -and -not $env:HANGZHI_QUESTION_PUBLIC_EGRESS -and (Test-Path -LiteralPath $questionPolicy)) {
    $choice = (Get-Content -LiteralPath $questionPolicy -Raw).Trim()
    if ($choice -notin @('true','false')) { Write-Warning 'Ignoring invalid public question egress policy; disabled.' }
    $QuestionPublicEgress = $choice -eq 'true'
}
$env:HANGZHI_QUESTION_PUBLIC_EGRESS = if ($QuestionPublicEgress -and -not $Offline) { 'true' } else { 'false' }
# Resolve the path in the same place as direct Python/Compose launches.
$ledgerJson = & $pythonExecutable -c 'import json; from backend.app.config import BUDGET_LEDGER_PATH; print(json.dumps(str(BUDGET_LEDGER_PATH)))'
if ($LASTEXITCODE -ne 0) { throw 'Cannot load application settings. Verify the Python environment.' }
$env:HANGZHI_BUDGET_LEDGER_PATH = $ledgerJson | ConvertFrom-Json
if (-not $Offline) {
    & $pythonExecutable -c 'from backend.app.model_gateway import model_gateway; model_gateway.check_accounting()'
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Model accounting not ready. The platform can still open; check the model status in the workspace.' }
}
$profile = $dataDirectory + '|' + $env:HANGZHI_DATABASE_URL + '|' + $env:HANGZHI_OFFLINE + '|' + $env:HANGZHI_AUTO_IMPROVE + '|' + $env:HANGZHI_QUESTION_PUBLIC_EGRESS + '|' + $env:HANGZHI_BUDGET_LEDGER_PATH
$modelProfile = @(Get-ChildItem Env: | Where-Object { $_.Name -like 'HANGZHI_UPSTREAM_*' -or $_.Name -in @('HANGZHI_MODEL_ID','HANGZHI_MODEL_ROUTE','DEEPSEEK_API_KEY_ZX','HANGZHI_CONTEXT_TOKENS','HANGZHI_MODEL_SLOTS') } | Sort-Object Name | ForEach-Object { $_.Name + '=' + $_.Value })
$profile += '|' + ($modelProfile -join '|')
$sha = [System.Security.Cryptography.SHA256]::Create()
try { $profileId = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($profile))).Replace('-','').ToLowerInvariant() } finally { $sha.Dispose() }
Remove-Variable profile, modelProfile
if ($BuildIfNeeded -and (Test-Path -LiteralPath 'frontend/dist/index.html')) {
    $builtAt = (Get-Item -LiteralPath 'frontend/dist/index.html').LastWriteTimeUtc
    $SkipBuild = -not (Get-ChildItem -Path 'frontend/src','frontend/index.html','frontend/package.json','frontend/vite.config.ts' -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTimeUtc -gt $builtAt } | Select-Object -First 1)
}
if (-not $SkipBuild) {
    Push-Location (Join-Path $projectRoot 'frontend')
    try {
        if (-not (Test-Path -LiteralPath 'node_modules')) { throw 'Frontend build dependencies are not prepared. Use the offline build or provision them before startup.' }
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
    } finally { Pop-Location }
}
if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'frontend/dist/index.html'))) { throw 'Build frontend before using -SkipBuild' }
$env:AGNO_TELEMETRY = 'false'
. (Join-Path $PSScriptRoot 'enable_case_media.ps1')
$serverState = Join-Path $localDirectory 'server.json'
$workerState = Join-Path $localDirectory 'worker.json'
$server = Get-PlatformRecord -Root $projectRoot -Kind server -Executables $pythonExecutable
$worker = Get-PlatformRecord -Root $projectRoot -Kind worker -Executables $pythonExecutable
foreach ($existing in @($server, $worker)) {
    if ($existing -and $existing.profile_id -ne $profileId) { throw 'Existing service uses a different database, model or policy. Stop it before switching.' }
}
if ($server -and [int]$server.port -ne $Port) { throw "This installation is already running on port $($server.port). Stop it before switching." }
if (-not $server) {
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { throw "Port $Port is occupied by another service. No new processes started." }
    $apiProcess = Start-Process -FilePath $pythonExecutable -ArgumentList @('-m','uvicorn','backend.app.main:app','--host','127.0.0.1','--port',$Port) -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $localDirectory 'v2-api.stdout.log') -RedirectStandardError (Join-Path $localDirectory 'v2-api.stderr.log') -PassThru
    @{pid=$apiProcess.Id;started=$apiProcess.StartTime.ToFileTimeUtc().ToString();port=$Port;root=$projectRoot;kind='api';executable=$pythonExecutable;profile_id=$profileId} | ConvertTo-Json | Set-Content -LiteralPath $serverState -Encoding utf8
}
$ready = $false
for ($attempt=0; $attempt -lt 30; $attempt++) {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v2/health" -TimeoutSec 2
        if ($health.version -eq '2.0.0' -and $health.service -eq 'hangzhi-agent-platform') { $ready = $true; break }
    } catch {}
    if ($apiProcess) { $apiProcess.Refresh(); if ($apiProcess.HasExited) { break } }
    Start-Sleep -Seconds 1
}
if (-not $ready) { throw 'API did not become ready; worker was not started. Inspect .local/v2-api.stderr.log.' }
if (-not $worker) {
    $workerProcess = Start-Process -FilePath $pythonExecutable -ArgumentList @('-m','backend.app.platform.worker') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $localDirectory 'v2-worker.stdout.log') -RedirectStandardError (Join-Path $localDirectory 'v2-worker.stderr.log') -PassThru
    @{pid=$workerProcess.Id;started=$workerProcess.StartTime.ToFileTimeUtc().ToString();root=$projectRoot;kind='worker';executable=$pythonExecutable;profile_id=$profileId} | ConvertTo-Json | Set-Content -LiteralPath $workerState -Encoding utf8
    Start-Sleep -Seconds 2
    $workerProcess.Refresh()
    if ($workerProcess.HasExited) { throw 'Worker exited; inspect .local/v2-worker.stderr.log.' }
}
Write-Output "Hangzhi v2: http://127.0.0.1:$Port"
if ($Offline) { Write-Output 'Model access: fully offline.' } else { Write-Output 'Model access: online gateway available for authorized, budgeted tasks.' }
Write-Output "Cross-task automatic improvement: $env:HANGZHI_AUTO_IMPROVE"
Write-Output 'API is ready; worker process is running. Check the operations page for its heartbeat.'
Write-Output 'Existing identities and lifetime budget are preserved. Fresh installations: read the private bootstrap-admin.json.'
} finally {
    Set-Location -LiteralPath $initialDirectory.Path
    foreach ($name in [Environment]::GetEnvironmentVariables('Process').Keys) {
        if (-not $originalEnvironment.Contains($name)) {
            [Environment]::SetEnvironmentVariable($name, $null, 'Process')
        } elseif ($originalEnvironment[$name] -cne [Environment]::GetEnvironmentVariable($name, 'Process')) {
            [Environment]::SetEnvironmentVariable($name, $originalEnvironment[$name], 'Process')
        }
    }
    foreach ($name in $originalEnvironment.Keys) {
        if ($null -eq [Environment]::GetEnvironmentVariable($name, 'Process')) {
            [Environment]::SetEnvironmentVariable($name, $originalEnvironment[$name], 'Process')
        }
    }
}
