"""Execute installer helpers with mocks; never install or register tasks."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PS = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), r'System32\WindowsPowerShell\v1.0\powershell.exe')
INSTALLER = Path(__file__).with_name('instalar.ps1')


@unittest.skipUnless(os.name == 'nt', 'Windows PowerShell 5.1 installer')
class InstallerTest(unittest.TestCase):
    def test_supervisor_restarts_reader_even_when_whatsapp_worker_survives(self):
        source = INSTALLER.with_name('supervisor.ps1').read_text(encoding='utf-8-sig')
        mocks = r'''
$env:ProgramData='C:\TestOnly'
function Get-CimInstance { param($ClassName,$Filter)
    [pscustomobject]@{ExecutablePath='C:\TestOnly\FuturoFichador\app\FuturoFichador.exe';CommandLine='FuturoFichador.exe --root C:\TestOnly --whatsapp-worker';ProcessId=11}
}
function Get-Content { throw 'No hay estado del lector' }
function Start-ScheduledTask { param($TaskName) Write-Output ('RESTART:'+ $TaskName) }
function Stop-Process { throw 'No debe detener WhatsApp' }
'''
        result = self.run_script(mocks + source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RESTART:Futuro Fichador - Agente', result.stdout)

    def run_script(self, script):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'prueba.ps1'
            path.write_text(script, encoding='utf-8-sig')
            return subprocess.run([PS, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(path)],
                capture_output=True, text=True, errors='replace', timeout=20)

    def test_upgrade_waits_for_processes_and_retries_locked_copy(self):
        script = r'''
$ErrorActionPreference='Stop'
$tokens=$null; $parseErrors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile('__INSTALLER__',[ref]$tokens,[ref]$parseErrors)
if ($parseErrors.Count) { throw 'Error de sintaxis en PowerShell 5.1' }
$definitions=$ast.FindAll({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst]},$false)
foreach ($definition in $definitions) { Invoke-Expression $definition.Extent.Text }
$script:gone=$false; $script:stopped=@(); $script:scans=0; $script:copies=0
function Get-CimInstance {
    param($ClassName,$Filter)
    $script:scans++
    if (-not $script:gone) {
        [pscustomobject]@{ExecutablePath='C:\TestOnly\FuturoFichador.exe';ProcessId=11}
        [pscustomobject]@{ExecutablePath='C:\TestOnly\FuturoFichador.exe';ProcessId=12}
        [pscustomobject]@{ExecutablePath='C:\OtherApp\FuturoFichador.exe';ProcessId=99}
    }
}
function Stop-Process {
    [CmdletBinding()]param($Id,[switch]$Force)
    $script:stopped += $Id
    if ($Id -eq 11) { $script:gone=$true }
    if ($Id -eq 12) { Write-Error 'El proceso hijo ya termino' }
}
function Start-Sleep { param($Milliseconds) }
function Copy-Item {
    [CmdletBinding()]param($LiteralPath,$Destination,[switch]$Force)
    $script:copies++
    if ($script:copies -eq 1) { throw [System.IO.IOException]::new('Archivo en uso') }
    if ($script:copies -eq 2) { throw [System.UnauthorizedAccessException]::new('Imagen del ejecutable aun bloqueada') }
}
Stop-FichadorWorker -ExePath 'C:\TestOnly\FuturoFichador.exe'
if ($script:scans -ne 2 -or ($script:stopped -join ',') -ne '11,12') { throw 'No espero el cierre o afecto otro programa' }
Copy-FichadorFile -Source 'ficticio.exe' -Destination 'destino.exe'
if ($script:copies -ne 3) { throw 'No reintento la copia bloqueada' }
Write-Output 'ACTUALIZACION_SIMULADA_OK'
'''.replace('__INSTALLER__', str(INSTALLER).replace("'", "''"))
        result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('ACTUALIZACION_SIMULADA_OK', result.stdout)

    def test_bootstrap_failure_records_error_and_pauses_without_elevation(self):
        text = INSTALLER.read_text(encoding='utf-8-sig')
        branch = 'if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {'
        self.assertEqual(text.count(branch), 1)
        # Force ONLY the elevation branch. All side-effect commands there are mocked.
        text = text.replace(branch, 'if ($true) {')
        mocks = r'''
function Start-Process { throw 'ERROR_SIMULADO_UAC' }
function Set-Content { }
function Read-Host { Write-Host 'PAUSA_REGISTRADA'; return '' }
'''
        result = self.run_script(mocks + text)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('ERROR_SIMULADO_UAC', result.stdout)
        self.assertIn('Registro del error:', result.stdout)
        self.assertIn('PAUSA_REGISTRADA', result.stdout)
