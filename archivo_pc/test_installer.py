"""Run the installer against fixture paths with every system mutation mocked."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.name == 'nt', 'Windows PowerShell')
class InstallerTests(unittest.TestCase):
    def test_install_and_repeat_preserve_archive_and_bind_reader_by_sid(self):
        source = Path(__file__).with_name('instalar.ps1').read_text(encoding='utf-8-sig')
        gate = 'if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {'
        self.assertEqual(source.count(gate), 1)
        source = source.replace(gate, 'if ($false) {')
        source = source.replace('$_.Exception.Message', "($_.Exception.Message + ' | ' + $_.ScriptStackTrace)")
        source = source.replace("[Environment]::GetFolderPath('CommonPrograms')", '$PSScriptRoot')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            program = root/'programa';(program/'_internal').mkdir(parents=True);(program/'ZapFast-Futuro').mkdir()
            for name in ('FuturoArchivo.exe','_internal/python312.dll','ZapFast-Futuro/zapfast.exe'):
                (program/name).write_bytes(b'non-executable fixture')
            (program/'ZapFast-Futuro/Futuro-edition.json').write_text(json.dumps({'sha256':hashlib.sha256(b'non-executable fixture').hexdigest()}))
            for name in ('Santiago','Garita'):(root/name).mkdir()
            private=root/'ProgramData/FuturoArchivo/privado';private.mkdir(parents=True)
            (private/'archivo.sqlite3').write_bytes(b'KEEP_FIXTURE_ARCHIVE')
            mocks=r'''
$script:actions=@();$script:permissions=@()
$env:ProgramData=Join-Path $PSScriptRoot 'ProgramData'
$env:ProgramFiles=Join-Path $PSScriptRoot 'ProgramFiles'
function Get-LocalUser {param($Name) $rid=if($Name -eq 'Santiago'){'1001'}else{'1002'}; [pscustomobject]@{Name=$Name;SID=[pscustomobject]@{Value=('S-1-5-21-1-2-3-'+$rid)}}}
function Get-ItemProperty {param($LiteralPath,$Name) $user=if($LiteralPath.EndsWith('1001')){'Santiago'}else{'Garita'};[pscustomobject]@{ProfileImagePath=(Join-Path $PSScriptRoot $user)}}
function icacls.exe {$script:permissions+=($args -join '|');$global:LASTEXITCODE=0}
function Get-ScheduledTask {param($TaskName)}
function Stop-ScheduledTask {param($TaskName)}
function New-ScheduledTaskAction {param($Execute,$Argument) [pscustomobject]@{Execute=$Execute;Argument=$Argument}}
function New-ScheduledTaskPrincipal {param($UserId,$LogonType,$RunLevel) [pscustomobject]@{UserId=$UserId;LogonType=$LogonType;RunLevel=$RunLevel}}
function New-ScheduledTaskTrigger {param([switch]$AtStartup,[switch]$AtLogOn,$User) 'FIXTURE_TRIGGER'}
function New-ScheduledTaskSettingsSet {'FIXTURE_SETTINGS'}
function Register-ScheduledTask {param($TaskName,$Action,$Trigger,$Principal,$Settings,[switch]$Force) $script:actions+=[pscustomobject]@{Name=$TaskName;Principal=$Principal;Action=$Action}}
function Start-ScheduledTask {param($TaskName)}
function New-Object {param($ComObject) $shell=[pscustomobject]@{};$shell|Add-Member ScriptMethod CreateShortcut {param($Path) $s=[pscustomobject]@{TargetPath=''};$s|Add-Member ScriptMethod Save {};return $s};return $shell}
function Read-Host {param($Prompt) ''}
'''
            script=root/'test.ps1'
            script.write_text('Import-Module (Join-Path $PSHOME "Modules/Microsoft.PowerShell.Utility/Microsoft.PowerShell.Utility.psd1")\nGet-Command Get-FileHash -ErrorAction Stop | Out-Null\n'+mocks+source+r'''
$cfg=Get-Content -LiteralPath (Join-Path $env:ProgramData 'FuturoArchivo\config.json') -Raw | ConvertFrom-Json
if ($cfg.reader_sid -ne 'S-1-5-21-1-2-3-1001') {throw 'Wrong reader SID'}
if ($script:actions.Count -ne 3) {throw 'Missing startup tasks'}
$system=@($script:actions|Where-Object {$_.Principal.UserId -eq 'S-1-5-18' -and $_.Action.Argument -eq '--collector'})
if ($system.Count -ne 1) {throw 'Collector not SYSTEM'}
if (@($script:actions|Where-Object {$_.Principal.LogonType -eq 'Interactive' -and $_.Action.Argument -eq '--watchdog'}).Count -ne 2) {throw 'Missing per-user watchdog'}
$privateAcl=@($script:permissions|Where-Object {$_ -match '\\privado\|'} )
if ($privateAcl.Count -ne 1 -or $privateAcl[0].Contains('1002')) {throw 'Garita can read private vault'}
Write-Output 'FIXTURE_INSTALL_OK'
''',encoding='utf-8-sig')
            shell=os.path.join(os.environ.get('SystemRoot',r'C:\Windows'),r'System32\WindowsPowerShell\v1.0\powershell.exe')
            environment=os.environ.copy();environment.pop('PSModulePath',None)
            for _ in range(2):
                result=subprocess.run([shell,'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script)],env=environment,capture_output=True,text=True,errors='replace',timeout=30)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn('FIXTURE_INSTALL_OK',result.stdout)
                self.assertEqual((private/'archivo.sqlite3').read_bytes(),b'KEEP_FIXTURE_ARCHIVE')
