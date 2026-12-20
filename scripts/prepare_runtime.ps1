param(
    [Parameter(Mandatory)][string]$PythonExecutable,
    [switch]$Offline, [switch]$SkipBuild, [switch]$BuildIfNeeded
)
# Called by start.ps1 from the project root, before private settings are loaded.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$localPython = Join-Path $root '.venv/Scripts/python.exe'
$dist = 'frontend/dist/index.html'
if ($BuildIfNeeded -and -not $SkipBuild -and (Test-Path -LiteralPath $dist)) {
    $builtAt = (Get-Item -LiteralPath $dist).LastWriteTimeUtc
    $sources = 'frontend/src','frontend/index.html','frontend/package.json','frontend/package-lock.json','frontend/vite.config.ts'
    $SkipBuild = -not (Get-ChildItem -Path $sources -Recurse -File | Where-Object { $_.LastWriteTimeUtc -gt $builtAt } | Select-Object -First 1)
}

function Get-ProjectUv {
    $command = Get-Command uv.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $tools = Join-Path $root '.local/uv'
    $uv = Join-Path $tools 'bin/uv.exe'
    if (-not (Test-Path -LiteralPath $uv)) {
        if ($Offline) { throw '离线安装需要预先准备 uv 和依赖缓存，或复制已构建的前端并安装锁定的 Python 依赖。' }
        $python = Get-Command python.exe -ErrorAction SilentlyContinue
        if (-not $python) { $python = Get-Command py.exe -ErrorAction SilentlyContinue }
        if (-not $python) { throw '首次启动需要 Python（含 pip）或 uv。安装后请重新启动。' }
        Write-Host '首次启动，正在本项目内准备安装工具…'
        & $python.Source -m pip --disable-pip-version-check install --only-binary=:all: --no-deps --no-warn-script-location --target $tools uv==0.12.15 | Out-Host
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $uv)) { throw '安装 uv 失败，请检查 Python、pip 和网络连接。' }
    }
    return $uv
}

$existing = Test-Path -LiteralPath $PythonExecutable -PathType Leaf
$needsPython = -not $existing
if ($existing -and $PythonExecutable -eq $localPython) {
    & $PythonExecutable -c 'from importlib.util import find_spec; import sys; sys.exit(any(find_spec(m) is None for m in (''dotenv'', ''uvicorn'', ''agno'', ''eryx'')))'
    $needsPython = $LASTEXITCODE -ne 0
}
$nodeHome = Join-Path $root '.venv/Lib/site-packages/nodejs_wheel'
$localNode = Join-Path $nodeHome 'node.exe'
$useLocalNode = -not $SkipBuild -and -not (
    (Get-Command npm.cmd -ErrorAction SilentlyContinue) -and
    (Get-Command node.exe -ErrorAction SilentlyContinue) -and
    ([int](& node.exe -p 'process.versions.node.split(''.'')[0]') -ge 20)
)
$needsNode = $useLocalNode -and -not (Test-Path -LiteralPath $localNode)

if ($needsPython -or $needsNode) {
    $previousEnvironment = $env:UV_PROJECT_ENVIRONMENT
    $previousDownloads = $env:UV_CONCURRENT_DOWNLOADS
    $previousTimeout = $env:UV_HTTP_TIMEOUT
    try {
        $uv = Get-ProjectUv
        $options = @('sync','--frozen','--inexact','--no-config')
        if ($Offline) { $options += '--offline' }
        if ($needsPython) {
            $options += '--no-dev'
            if ($needsNode) { $options += '--group','frontend-build' }
        } else {
            $options += '--only-group','frontend-build'
        }
        if ($existing -and $PythonExecutable -eq $localPython) { $options += '--python',$PythonExecutable }
        $env:UV_PROJECT_ENVIRONMENT = Join-Path $root '.venv'
        # Limit simultaneous large downloads on a new, uncached installation.
        if (-not $previousDownloads) { $env:UV_CONCURRENT_DOWNLOADS = '4' }
        if (-not $previousTimeout) { $env:UV_HTTP_TIMEOUT = '90' }
        Write-Host '正在按项目锁文件准备运行环境，首次安装可能需要几分钟…'
        & $uv @options
        if ($LASTEXITCODE -ne 0) { throw '安装依赖失败。请检查网络或离线依赖缓存。' }
    } catch {
        if (-not $existing -or $needsNode) { throw }
        Write-Warning "$_ 将继续使用已有环境，部分功能可能暂时不可用。"
    } finally {
        $env:UV_PROJECT_ENVIRONMENT = $previousEnvironment
        $env:UV_CONCURRENT_DOWNLOADS = $previousDownloads
        $env:UV_HTTP_TIMEOUT = $previousTimeout
    }
}

if (-not $SkipBuild) {
    $npm = 'npm.cmd'
    $prefix = @()
    $initialPath = $env:Path
    Push-Location (Join-Path $root 'frontend')
    try {
        if ($useLocalNode) {
            $env:Path = "$nodeHome;$initialPath"
            $npm = $localNode
            $prefix = @(Join-Path $nodeHome 'lib/node_modules/npm/bin/npm-cli.js')
        }
        if (-not (Test-Path -LiteralPath 'node_modules/.bin/vite.cmd') -or -not (Test-Path -LiteralPath 'node_modules/.bin/tsc.cmd')) {
            $options = @('ci','--include=dev','--no-audit','--no-fund')
            if ($Offline) { $options += '--offline' }
            & $npm @prefix @options
            if ($LASTEXITCODE -ne 0) { throw '未能准备前端依赖。请检查网络或离线 npm 缓存。' }
        }
        & $npm @prefix run build
        if ($LASTEXITCODE -ne 0) { throw '前端构建失败，请检查上方提示。' }
    } finally {
        Pop-Location
        $env:Path = $initialPath
    }
}
if (-not (Test-Path -LiteralPath $dist)) { throw '前端尚未构建，请去掉 -SkipBuild 后重新启动。' }
