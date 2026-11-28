<# Install a verified Studio ZIP at a stable path, preserving the previous app. #>
[CmdletBinding()]
param(
    [string]$ZipPath = '',
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Memdex-Studio\app'),
    [switch]$NoDesktopShortcut,
    [switch]$NoStartMenuShortcut,
    [switch]$Launch,
    [switch]$NoRestart
)

function Assert-StudioPath([string]$Path, [string]$Root) {
    $full = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    $base = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    if ($full -ne $base -and -not $full.StartsWith($base + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path is outside the Studio installation: $full"
    }
    $cursor = $full
    while ($cursor) {
        if (Test-Path -LiteralPath $cursor) {
            $item = Get-Item -LiteralPath $cursor -Force
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Linked installation paths are not supported: $cursor" }
        }
        $cursor = Split-Path -Parent $cursor
    }
    return $full
}

function Get-StudioHash([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') }
    finally { $sha.Dispose(); $stream.Dispose() }
}

function Get-StudioFiles([string]$Folder) {
    $pending = New-Object 'System.Collections.Generic.Stack[string]'
    $pending.Push($Folder)
    while ($pending.Count) {
        foreach ($item in @(Get-ChildItem -LiteralPath $pending.Pop() -Force)) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Linked item in existing installation: $($item.FullName)" }
            if ($item.PSIsContainer) { $pending.Push($item.FullName) } else { $item }
        }
    }
}

function Enter-StudioHostLock {
    $tool = Join-Path $env:USERPROFILE '.agents\skills\safe-ops\bin\host-lock.cjs'
    if (-not (Test-Path -LiteralPath $tool)) { return $null }
    $node = (Get-Command node.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    $lock = Join-Path $env:USERPROFILE '.safe-ops\host.lock'
    $owner = 'memdex-studio-' + $PID + '-' + [guid]::NewGuid().ToString('N')
    & $node $tool acquire --lock $lock --owner $owner --purpose 'Update Memdex Studio and its shortcuts' | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Another host mutation holds the safe-ops lock. No installation was changed.' }
    return @{ Node=$node; Tool=$tool; Lock=$lock; Owner=$owner }
}

function Exit-StudioHostLock($Lock) {
    if ($Lock) {
        & $Lock.Node $Lock.Tool release --lock $Lock.Lock --owner $Lock.Owner | Out-Host
        if ($LASTEXITCODE -ne 0) { Write-Warning 'Could not release the safe-ops lock; inspect its owner before another update.' }
    }
}

function Test-StudioPayload([string]$Folder) {
    foreach ($relative in @('Memdex-Studio.exe','resources\app\package.json','resources\app\main.cjs',
                           'resources\app\preload.cjs','resources\runtime\python.exe',
                           'resources\runtime\Lib\site-packages\memdex\board_assets\studio.ico')) {
        if (-not (Test-Path -LiteralPath (Join-Path $Folder $relative) -PathType Leaf)) { throw "Incomplete Studio package: $relative" }
    }
    $package = Get-Content -Raw -LiteralPath (Join-Path $Folder 'resources\app\package.json') | ConvertFrom-Json
    if ($package.name -ne 'memdex-studio' -or $package.version -notmatch '^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$') {
        throw 'Invalid Studio package identity.'
    }
    & (Join-Path $Folder 'resources\runtime\python.exe') -I -B -c 'from memdex import studio_rpc'
    if ($LASTEXITCODE -ne 0) { throw 'The staged Studio Python runtime failed its import check.' }
    return $package.version
}

function Get-StudioProcesses([string]$Folder) {
    $prefix = $Folder.TrimEnd('\') + '\'
    @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) })
}

function Stop-StudioForUpdate([string]$Folder) {
    $running = @(Get-StudioProcesses $Folder)
    if (-not $running.Count) { return $false }
    Write-Host 'Asking the installed Studio to close normally...'
    foreach ($proc in $running) {
        try {
            $window = Get-Process -Id $proc.ProcessId -ErrorAction SilentlyContinue
            if ($window -and $window.MainWindowHandle -ne 0) { [void]$window.CloseMainWindow() }
        } catch {
            # Electron children may exit between enumeration and CloseMainWindow.
            # The bounded check below still refuses replacement if anything remains.
            Write-Verbose "Process changed while requesting close: $($proc.ProcessId)"
        }
    }
    $deadline = [DateTime]::UtcNow.AddSeconds(20)
    do {
        if (-not @(Get-StudioProcesses $Folder).Count) { return $true }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'Studio is still running. Close its windows and retry. The installed app has not been replaced.'
}

function Set-StudioShortcut([string]$Link, [string]$Folder) {
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($Link)
    $shortcut.TargetPath = Join-Path $Folder 'Memdex-Studio.exe'
    $shortcut.WorkingDirectory = $Folder
    $shortcut.Arguments = ''
    $shortcut.IconLocation = (Join-Path $Folder 'resources\runtime\Lib\site-packages\memdex\board_assets\studio.ico') + ',0'
    $shortcut.Description = 'Memdex Studio'
    $shortcut.Save()
    $check = $shell.CreateShortcut($Link)
    if ($check.TargetPath -ne $shortcut.TargetPath -or $check.WorkingDirectory -ne $Folder -or $check.Arguments) { throw "Shortcut verification failed: $Link" }
    Write-Host "Shortcut updated: $Link"
}

function Get-StudioShortcutPaths([bool]$Desktop, [bool]$StartMenu) {
    if ($Desktop) { Join-Path ([Environment]::GetFolderPath('Desktop')) 'Memdex Studio.lnk' }
    if ($StartMenu) { Join-Path ([Environment]::GetFolderPath('Programs')) 'Memdex Studio.lnk' }
}

function Install-Studio {
    [CmdletBinding()]
    param(
        [string]$ZipPath = '',
        [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Memdex-Studio\app'),
        [switch]$NoDesktopShortcut, [switch]$NoStartMenuShortcut,
        [switch]$Launch, [switch]$NoRestart
    )
    $ErrorActionPreference = 'Stop'
    $root = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'Memdex-Studio'))
    $expected = Join-Path $root 'app'
    if ([IO.Path]::GetFullPath($InstallDir) -ne $expected) { throw "Use the managed Studio installation path: $expected" }
    $InstallDir = Assert-StudioPath $InstallDir $root
    $repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
    if (-not $ZipPath) {
        $receipt = Join-Path $repo 'dist\studio-build.txt'
        if (-not (Test-Path -LiteralPath $receipt)) { throw 'Build Studio first, or pass -ZipPath.' }
        $ZipPath = (Get-Content -Raw -LiteralPath $receipt).Trim() + '.zip'
    }
    $ZipPath = (Get-Item -LiteralPath $ZipPath -ErrorAction Stop).FullName
    $checksum = (Get-Content -Raw -LiteralPath ($ZipPath + '.sha256')).Trim() -split '\s+'
    if ($checksum[0] -notmatch '^[0-9a-fA-F]{64}$') { throw 'Missing or invalid ZIP SHA-256 checksum.' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = $null; $hostLock = $null; $appLock = $null
    $previousMoved = $false; $promoted = $false; $wasRunning = $false; $success = $false
    $links = @(); $changedLinks = @()
    try {
        $archive = [IO.Compression.ZipFile]::OpenRead($ZipPath)
        if ((Get-StudioHash $ZipPath) -ne $checksum[0]) { throw 'ZIP SHA-256 mismatch. Installation was not changed.' }
        $top = $null; $bytes = 0L
        $names = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
        foreach ($entry in $archive.Entries) {
            $name = $entry.FullName.Replace('\','/').TrimEnd('/')
            $parts = $name.Split('/')
            if ($parts.Count -lt 1 -or @($parts | Where-Object { $_ -in @('','..','.') -or $_ -match '[:<>"|?*]' -or $_.EndsWith('.') -or $_.EndsWith(' ') }).Count -gt 0) { throw "Unsafe archive path: $($entry.FullName)" }
            if ($parts[0] -notmatch '^Memdex-Studio-[0-9A-Za-z.-]+-Windows-x64$') { throw 'Unexpected Studio ZIP layout.' }
            if ($null -eq $top) { $top = $parts[0] }
            if ($top -ne $parts[0] -or -not $names.Add($name)) { throw 'The ZIP must contain exactly one app with unique paths.' }
            if ((($entry.ExternalAttributes -shr 16) -band 0xF000) -eq 0xA000) { throw 'Symlinks in the package are not supported.' }
            $bytes += $entry.Length
        }
        if (-not $top -or $archive.Entries.Count -gt 20000 -or $bytes -gt 2GB) { throw 'Empty or oversized Studio ZIP.' }
        $hostLock = Enter-StudioHostLock
        [void][IO.Directory]::CreateDirectory($root)
        $lockPath = Assert-StudioPath (Join-Path $root '.update.lock') $root
        try { $appLock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None') }
        catch { throw 'Another Studio update is running. Retry when it finishes.' }
        $stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,6)
        $transaction = Assert-StudioPath (Join-Path $root "updates\$stamp") $root
        $staging = Assert-StudioPath (Join-Path $transaction 'staging') $root
        $backup = Assert-StudioPath (Join-Path $transaction 'previous-app') $root
        [void][IO.Directory]::CreateDirectory($staging)
        Write-Host "Install target: $InstallDir"
        Write-Host "Recovery folder: $transaction"
        [IO.Compression.ZipFile]::ExtractToDirectory($ZipPath, $staging)
        $inner = Assert-StudioPath (Join-Path $staging $top) $root
        $version = Test-StudioPayload $inner
        $links = @(Get-StudioShortcutPaths (!$NoDesktopShortcut) (!$NoStartMenuShortcut))
        $savedLinks = @()
        foreach ($link in $links) {
            $saved = Join-Path $transaction ('shortcut-' + $savedLinks.Count + '.lnk')
            $existed = Test-Path -LiteralPath $link
            if ($existed) {
                if ((Get-Item -LiteralPath $link -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Linked shortcut file is not supported: $link" }
                Copy-Item -LiteralPath $link -Destination $saved
            }
            $savedLinks += @{ Path=$link; Backup=$saved; Existed=$existed }
        }
        @{ InstallDir=$InstallDir; PreviousApp=$backup; SourceZip=$ZipPath; Sha256=$checksum[0]; Version=$version; Shortcuts=$savedLinks } |
            ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $transaction 'update.json') -Encoding UTF8
        $wasRunning = Stop-StudioForUpdate $InstallDir
        $InstallDir = Assert-StudioPath $InstallDir $root
        $backup = Assert-StudioPath $backup $root
        $inner = Assert-StudioPath $inner $root
        if (Test-Path -LiteralPath $InstallDir) {
            $manifest = @(Get-StudioFiles $InstallDir | ForEach-Object {
                @{ Path=$_.FullName.Substring($InstallDir.Length + 1); Bytes=$_.Length; Sha256=(Get-StudioHash $_.FullName) }
            })
            ConvertTo-Json -InputObject $manifest -Depth 3 | Set-Content -LiteralPath (Join-Path $transaction 'previous-files.json') -Encoding UTF8
            Move-Item -LiteralPath $InstallDir -Destination $backup
            $previousMoved = $true
            foreach ($file in $manifest) {
                if ((Get-StudioHash (Join-Path $backup $file.Path)) -ne $file.Sha256) { throw 'Previous app backup verification failed.' }
            }
        }
        Move-Item -LiteralPath $inner -Destination $InstallDir
        $promoted = $true
        [void](Test-StudioPayload $InstallDir)
        foreach ($saved in $savedLinks) { $changedLinks += $saved; Set-StudioShortcut $saved.Path $InstallDir }
        'complete' | Set-Content -LiteralPath (Join-Path $transaction 'status.txt') -Encoding ASCII
        $success = $true
        Write-Host "Installed Studio $version at $InstallDir" -ForegroundColor Green
        if ($previousMoved) { Write-Host "Previous app preserved: $backup" }
    } catch {
        $failure = $_
        if ($promoted) {
            $failed = Assert-StudioPath (Join-Path $transaction 'failed-app') $root
            $InstallDir = Assert-StudioPath $InstallDir $root
            Move-Item -LiteralPath $InstallDir -Destination $failed
        }
        if ($previousMoved) {
            $backup = Assert-StudioPath $backup $root
            Move-Item -LiteralPath $backup -Destination $InstallDir
            Write-Warning 'Update failed; the previous app was restored.'
        }
        foreach ($saved in $changedLinks) {
            if ($saved.Existed) { Copy-Item -LiteralPath $saved.Backup -Destination $saved.Path -Force }
            elseif (Test-Path -LiteralPath $saved.Path) { Move-Item -LiteralPath $saved.Path -Destination ($saved.Backup + '.failed') }
        }
        if ($wasRunning -and -not $NoRestart -and (Test-Path -LiteralPath (Join-Path $InstallDir 'Memdex-Studio.exe'))) {
            Start-Process -FilePath (Join-Path $InstallDir 'Memdex-Studio.exe') -WorkingDirectory $InstallDir
        }
        throw $failure
    } finally {
        if ($archive) { $archive.Dispose() }
        if ($appLock) { $appLock.Dispose() }
        Exit-StudioHostLock $hostLock
    }
    if ($success -and ($Launch -or ($wasRunning -and -not $NoRestart))) {
        try { Start-Process -FilePath (Join-Path $InstallDir 'Memdex-Studio.exe') -WorkingDirectory $InstallDir }
        catch { Write-Warning "Update succeeded, but Studio could not open. Use the desktop shortcut. $($_.Exception.Message)" }
    }
}

if ($MyInvocation.InvocationName -ne '.') { Install-Studio @PSBoundParameters }
