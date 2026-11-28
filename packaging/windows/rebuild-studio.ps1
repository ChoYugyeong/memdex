<# Double-click rebuild-studio.bat to build, update the installed app and open it. #>
[CmdletBinding()]
param(
    [switch]$NoOpen,
    [switch]$NoPause,
    [switch]$BuildOnly,
    [switch]$CheckOnly
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$exitCode = 1
$transcribing = $false
$previousUtf8 = $env:PYTHONUTF8

try {
    $env:PYTHONUTF8 = '1'
    Write-Host 'Memdex Studio - local Windows rebuild' -ForegroundColor Cyan
    Write-Host "Source: $repo"
    Write-Host 'Checking Python and existing Studio dependencies...'

    $candidates = @()
    $venvPython = Join-Path $repo '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $venvPython) {
        $candidates += @{ Exe = $venvPython; Prefix = @() }
    }
    foreach ($name in @('python.exe', 'py.exe')) {
        $command = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        # Avoid the Windows Store alias opening a setup window during a build.
        if ($command -and $command.Source -notlike '*\Microsoft\WindowsApps\*') {
            $candidates += @{ Exe = $command.Source; Prefix = $(if ($name -eq 'py.exe') { @('-3') } else { @() }) }
        }
    }
    $python = $null
    $probe = "import os,sys; import pip._vendor.packaging.requirements; assert os.name == 'nt' and sys.implementation.name == 'cpython' and sys.version_info >= (3,10) and sys.maxsize > 2**32; print(sys.executable)"
    foreach ($candidate in $candidates) {
        $commandPath = $candidate.Exe
        $prefix = @($candidate.Prefix)
        try {
            $result = & $commandPath @prefix -c $probe 2>&1
            if ($LASTEXITCODE -eq 0) { $python = $candidate; break }
        } catch { continue }
    }
    if (-not $python) { throw 'Windows x64 CPython 3.10+ with pip is required. See docs/studio-release.ko.md.' }
    foreach ($relative in @(
        'studio\node_modules\electron\dist\electron.exe',
        'studio\node_modules\@xterm\xterm\package.json',
        'studio\node_modules\@xterm\addon-fit\package.json',
        'studio\node_modules\node-pty\prebuilds\win32-x64\conpty.node'
    )) {
        if (-not (Test-Path -LiteralPath (Join-Path $repo $relative))) {
            throw "Missing build dependency: $relative. Complete the one-time setup in docs/studio-release.ko.md."
        }
    }
    Write-Host "Python: $($result | Select-Object -Last 1)"
    if ($CheckOnly) {
        Write-Host 'Build prerequisites OK. No build was created.' -ForegroundColor Green
    } else {
        $stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 6)
        $destination = Join-Path $repo "dist\local\$stamp"
        New-Item -ItemType Directory -Path $destination | Out-Null
        $log = Join-Path $destination 'build.log'
        Start-Transcript -LiteralPath $log | Out-Null
        $transcribing = $true
        Write-Host "Output: $destination"
        Write-Host 'Packaging the app, Python runtime, ZIP and SHA-256. This may take a few minutes...'
        $commandPath = $python.Exe
        $prefix = @($python.Prefix)
        & $commandPath @prefix (Join-Path $PSScriptRoot 'build.py') --studio-dist $destination
        if ($LASTEXITCODE -ne 0) { throw "Build failed (exit $LASTEXITCODE). See $log" }
        $version = (Get-Content -Raw -LiteralPath (Join-Path $repo 'studio\package.json') | ConvertFrom-Json).version
        $app = Join-Path $destination "Memdex-Studio-$version-Windows-x64\Memdex-Studio.exe"
        if (-not (Test-Path -LiteralPath $app)) { throw "Build completed without the expected app: $app" }
        Write-Host "`nBuild complete." -ForegroundColor Green
        Write-Host "Build log: $log"
        if (-not $BuildOnly) {
            Write-Host 'Updating the installed Studio and Desktop / Start Menu shortcuts...'
            & (Join-Path $PSScriptRoot 'install-studio.ps1') -ZipPath ((Split-Path -Parent $app) + '.zip') -Launch:(!$NoOpen) -NoRestart:$NoOpen
            Write-Host 'Rebuild and installed-app update complete. Use your usual Memdex Studio shortcut.' -ForegroundColor Green
        } elseif (-not $NoOpen) {
            Write-Host "Build only. Run the new app: $app"
            try { Start-Process -FilePath explorer.exe -ArgumentList ('"' + (Split-Path -Parent $app) + '"') }
            catch { Write-Warning "Could not open Explorer. Open the output folder above. $($_.Exception.Message)" }
        }
    }
    $exitCode = 0
} catch {
    Write-Host "`nRebuild failed: $($_.Exception.Message)" -ForegroundColor Red
    if ($transcribing) { Write-Host "Build log: $log" }
} finally {
    if ($transcribing) { Stop-Transcript | Out-Null }
    [Environment]::SetEnvironmentVariable('PYTHONUTF8', $previousUtf8, 'Process')
    if (-not $NoPause) { [void](Read-Host 'Press Enter to close') }
}
exit $exitCode
