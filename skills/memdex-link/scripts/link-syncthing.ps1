<#
.SYNOPSIS
Sets up Syncthing on this Windows machine to carry the memdex shared folder (and, if asked, the Claude
Code history folder) to your other machine. Deletes nothing and can be run again.

.EXAMPLE
# 1. On each machine, print its device id:
powershell -NoProfile -ExecutionPolicy Bypass -File link-syncthing.ps1 -SharedFolder C:\memdex-shared
# 2. On each machine, add the other one:
powershell -NoProfile -ExecutionPolicy Bypass -File link-syncthing.ps1 -SharedFolder C:\memdex-shared -PeerId <other machine's id> -PeerName laptop
#>
param(
    [Parameter(Mandatory)][string]$SharedFolder,          # same purpose on every machine; the path may differ
    [string]$PeerId,                                      # the other machine's Syncthing device id
    [string]$PeerName = 'peer',
    [switch]$ClaudeHistory,                               # also share %USERPROFILE%\.claude\projects
    [string]$SyncthingHome = "$env:LOCALAPPDATA\memdex-link\syncthing",
    [switch]$DryRun                                       # print the steps, change nothing
)
$ErrorActionPreference = 'Stop'

function Step([string]$What, [scriptblock]$Do) {
    if ($DryRun) { "would: $What" } else { "$What"; & $Do }
}

$pkg = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages"
function Find-Syncthing {
    $cmd = Get-Command syncthing.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $hit = Get-ChildItem $pkg -Recurse -Filter syncthing.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($hit) { return $hit.FullName }
}
$s = Find-Syncthing
if (-not $s) {
    Step 'install Syncthing with winget' {
        winget install --id Syncthing.Syncthing -e --accept-source-agreements --accept-package-agreements
    }
    $s = Find-Syncthing
    if (-not $s -and -not $DryRun) { throw 'syncthing.exe was not found after the install' }
}

if (-not (Test-Path "$SyncthingHome\config.xml")) {
    Step "create the Syncthing configuration in $SyncthingHome" {
        New-Item -ItemType Directory -Force $SyncthingHome | Out-Null
        & $s generate --home $SyncthingHome | Out-Null
    }
}

$task = Get-ScheduledTask -TaskName 'Syncthing' -ErrorAction SilentlyContinue
if (-not $task) {
    Step 'register the logon task "Syncthing" and start it' {
        $action = New-ScheduledTaskAction -Execute $s -Argument "serve --home `"$SyncthingHome`" --no-browser --no-upgrade --log-file `"$SyncthingHome\syncthing.log`""
        # The qualified name (MACHINE\user): on a computer named like its account, the bare name is
        # ambiguous and the registration fails with "The parameter is incorrect".
        $me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $me
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable
        Register-ScheduledTask -TaskName 'Syncthing' -Action $action -Trigger $trigger -Settings $settings | Out-Null
        Start-ScheduledTask -TaskName 'Syncthing'
        Start-Sleep 12
    }
} elseif ($task.State -ne 'Running') {
    Step 'start the existing task "Syncthing"' { Start-ScheduledTask -TaskName 'Syncthing'; Start-Sleep 12 }
}

$c = @('cli', '--home', $SyncthingHome)
$folders = @(@{ Id = 'memdex-sync'; Label = 'memdex sync'; Path = $SharedFolder; KeepDays = 30 })
if ($ClaudeHistory) {
    $folders += @{ Id = 'claude-projects'; Label = 'Claude Code history'; Path = "$env:USERPROFILE\.claude\projects"; KeepDays = 365 }
}
function Read-Config([string[]]$Path) {
    # Lists come from the running Syncthing; before it exists there is nothing to list.
    if (-not $s -or -not (Test-Path "$SyncthingHome\config.xml")) { return @() }
    $ErrorActionPreference = 'Continue'
    try { return @(& $s @c config @Path list 2>$null) } catch { return @() }
}
$haveFolders = Read-Config 'folders'
$haveDevices = Read-Config 'devices'

foreach ($f in $folders) {
    $id = $f.Id
    if ($haveFolders -notcontains $id) {
        Step "share $($f.Path) as Syncthing folder '$id' (deletions are not propagated, replaced files kept $($f.KeepDays) days)" {
            New-Item -ItemType Directory -Force (Join-Path $f.Path '.stfolder') | Out-Null
            & $s @c config folders add --id $id --label $f.Label --path $f.Path --type sendreceive --ignore-delete --fswatcher-enabled
            & $s @c config folders $id versioning type set staggered
            & $s @c config folders $id versioning params set maxAge ($f.KeepDays * 86400)
            & $s @c config folders $id versioning fspath set "$SyncthingHome\versions\$id"
        }
    }
}

if ($PeerId) {
    if ($haveDevices -notcontains $PeerId) {
        Step "add device $PeerName" { & $s @c config devices add --device-id $PeerId --name $PeerName }
    }
    foreach ($f in $folders) {
        $id = $f.Id
        $shared = if ($haveFolders -contains $id) { Read-Config 'folders', $id, 'devices' } else { @() }
        if ($shared -notcontains $PeerId) {
            Step "share folder '$id' with $PeerName" { & $s @c config folders $id devices add --device-id $PeerId }
        }
    }
    ''
    if ($DryRun) { 'Dry run: nothing was changed.' } else { 'Done. Status page: http://127.0.0.1:8384' }
    "When the folder shows Up to Date on both machines: memdex sync `"$SharedFolder`" --name <a short name for this machine>"
} elseif ($s -and (Test-Path "$SyncthingHome\config.xml")) {
    ''
    "This machine's device id: $(& $s device-id --home $SyncthingHome)"
    'Run this script again on each machine with -PeerId <the other machine''s id>.'
}
