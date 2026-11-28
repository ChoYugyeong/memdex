"""Run the installer against isolated fake payloads; never touch installed apps/links."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

SCRIPT = Path(__file__).resolve().parents[1] / 'packaging/windows/install-studio.ps1'
TOP = 'Memdex-Studio-0.1.0-preview.24-Windows-x64'


@unittest.skipUnless(os.name == 'nt' and shutil.which('powershell.exe'), 'Windows installer')
class StudioInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='memdex-install-')
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'Memdex-Studio'
        self.app = self.root / 'app'
        self.app.mkdir(parents=True)
        (self.app / 'payload.txt').write_text('old app', encoding='utf8')
        self.zip = self.base / 'studio.zip'
        self.write_zip({TOP + '/payload.txt':'new app'})

    def write_zip(self, entries):
        with zipfile.ZipFile(self.zip, 'w') as out:
            for name, content in entries.items():out.writestr(name, content)
        Path(str(self.zip)+'.sha256').write_text(hashlib.sha256(self.zip.read_bytes()).hexdigest()+'  studio.zip',encoding='ascii')

    def run_installer(self, before='', flags='-NoDesktopShortcut -NoStartMenuShortcut', expect=0):
        def quote(value):return "'"+str(value).replace("'","''")+"'"
        script = "$ErrorActionPreference='Stop'\n[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)\n"
        script += '$env:LOCALAPPDATA='+quote(self.base)+'\n. '+quote(SCRIPT)+'\n'
        script += '''
$realStop = ${function:Stop-StudioForUpdate}
function Enter-StudioHostLock { return $null }
function Stop-StudioForUpdate([string]$Folder) { return $false }
function Test-StudioPayload([string]$Folder) {
  if ((Get-Content -Raw -LiteralPath (Join-Path $Folder 'payload.txt')) -ne 'new app') { throw 'Invalid fixture payload' }
  return '0.1.0-preview.24'
}
'''
        script += before + '\ntry { Install-Studio -ZipPath '+quote(self.zip)+' -NoRestart '+flags+'; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }\n'
        runner=self.base/'run.ps1';runner.write_text(script,encoding='utf-8-sig')
        result=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(runner)],capture_output=True,text=True,encoding='utf8',errors='replace',timeout=35)
        self.assertEqual(result.returncode,expect,result.stdout+result.stderr)
        return result.stdout+result.stderr

    def assert_old(self):
        self.assertEqual((self.app/'payload.txt').read_text(),'old app')

    def test_success_preserves_verified_previous_app(self):
        self.run_installer()
        self.assertEqual((self.app/'payload.txt').read_text(),'new app')
        transaction=next((self.root/'updates').iterdir())
        self.assertEqual((transaction/'previous-app/payload.txt').read_text(),'old app')
        manifest=json.loads((transaction/'previous-files.json').read_text(encoding='utf-8-sig'))
        self.assertEqual(manifest[0]['Sha256'].lower(),hashlib.sha256(b'old app').hexdigest())
        self.assertEqual((transaction/'status.txt').read_text().strip(),'complete')

    def test_checksum_rejection_preserves_install(self):
        Path(str(self.zip)+'.sha256').write_text('0'*64+'  studio.zip')
        output=self.run_installer(expect=1)
        self.assertIn('SHA-256 mismatch',output);self.assert_old()
        self.assertFalse((self.root/'updates').exists())

    def test_traversal_and_multiple_roots_rejected(self):
        for entries in [{TOP+'/../../escape.txt':'bad'}, {TOP+'/payload.txt':'new app','Memdex-Studio-2.0.0-Windows-x64/file':'bad'}]:
            with self.subTest(entries=entries):
                self.write_zip(entries);self.run_installer(expect=1);self.assert_old()
                self.assertFalse((self.base/'escape.txt').exists())

    def test_outside_install_path_rejected(self):
        output=self.run_installer(flags="-InstallDir 'C:\\Windows' -NoDesktopShortcut -NoStartMenuShortcut",expect=1)
        self.assertIn('managed Studio installation path',output);self.assert_old()

    def test_app_lock_blocks_second_installer(self):
        output=self.run_installer(before="$held=[IO.File]::Open((Join-Path $env:LOCALAPPDATA 'Memdex-Studio\\.update.lock'),'OpenOrCreate','ReadWrite','None')",expect=1)
        self.assertIn('Another Studio update is running',output);self.assert_old()

    def test_failed_close_never_moves_installed_app(self):
        output=self.run_installer(before="function Stop-StudioForUpdate([string]$Folder) { throw 'Still running fixture' }",expect=1)
        self.assertIn('Still running fixture',output);self.assert_old()
        self.assertFalse(list((self.root/'updates').glob('*/previous-app')))

    def test_process_exit_during_close_is_not_an_install_failure(self):
        before='''
Set-Item function:Stop-StudioForUpdate $realStop
$script:polls=0
function Get-StudioProcesses([string]$Folder) {
  $script:polls++
  if ($script:polls -eq 1) { [pscustomobject]@{ProcessId=123} }
}
function Get-Process {
  param($Id,$ErrorAction)
  $proc=[pscustomobject]@{MainWindowHandle=1}
  Add-Member -InputObject $proc -MemberType ScriptMethod -Name CloseMainWindow -Value { throw [InvalidOperationException]::new('Process has exited') }
  $proc
}
'''
        self.run_installer(before=before)
        self.assertEqual((self.app/'payload.txt').read_text(),'new app')

    def test_failure_after_promotion_restores_previous(self):
        before='''
$script:checks=0
function Test-StudioPayload([string]$Folder) {
  $script:checks++
  if ($script:checks -eq 2) { throw 'Post-move validation failed' }
  return '0.1.0-preview.24'
}
'''
        output=self.run_installer(before=before,expect=1)
        self.assertIn('previous app was restored',output);self.assert_old()
        failed=next((self.root/'updates').glob('*/failed-app/payload.txt'))
        self.assertEqual(failed.read_text(),'new app')

    def test_shortcut_failure_restores_old_links_and_app(self):
        (self.base/'desktop.lnk').write_text('old desktop')
        (self.base/'start.lnk').write_text('old start')
        before='''
function Get-StudioShortcutPaths([bool]$Desktop,[bool]$StartMenu) {
  Join-Path $env:LOCALAPPDATA 'desktop.lnk'
  Join-Path $env:LOCALAPPDATA 'start.lnk'
}
function Set-StudioShortcut([string]$Link,[string]$Folder) {
  'new shortcut' | Set-Content -LiteralPath $Link
  if ($Link.EndsWith('start.lnk')) { throw 'Shortcut save failed' }
}
'''
        output=self.run_installer(before=before,flags='',expect=1);self.assert_old()
        self.assertIn('Shortcut save failed',output)
        self.assertTrue(list((self.root/'updates').glob('*/failed-app/payload.txt')))
        self.assertEqual((self.base/'desktop.lnk').read_text(),'old desktop')
        self.assertEqual((self.base/'start.lnk').read_text(),'old start')


if __name__=='__main__':unittest.main()
