# Run once as administrator on the clock PC, never on the development PC.
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"' + $PSCommandPath + '"'))
    exit
}
$root = Join-Path $env:ProgramData 'FuturoFichador'
$appDir = Join-Path $root 'app'
$privateDir = Join-Path $root 'privado'
$statusDir = Join-Path $root 'estado'
foreach ($dir in @($root, $appDir, $privateDir, $statusDir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
# Numeric SIDs work on Spanish Windows. Regular users cannot modify executable code or secrets.
& icacls.exe $root /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)RX' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron proteger los permisos' }
& icacls.exe $privateDir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron proteger la cola y clave' }
$exe = Join-Path $appDir 'FuturoFichador.exe'
$taskName = 'Futuro Fichador - Supervisor'
$agentTask = 'Futuro Fichador - Agente'
Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
Stop-ScheduledTask -TaskName $agentTask -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='FuturoFichador.exe'" | Where-Object { $_.ExecutablePath -eq $exe } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
foreach ($file in @('FuturoFichador.exe','supervisor.ps1','indicador.ps1','indicador.vbs')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $appDir -Force
}
# Restart only this installation's indicators; their watchdogs reopen the updated UI.
$indicatorPath = [Regex]::Escape((Join-Path $appDir 'indicador.ps1'))
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object {
    $_.CommandLine -and $_.CommandLine -match ('(?i)-File\s+"?' + $indicatorPath + '"?(?:\s|$)')
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
$configPath = Join-Path $privateDir 'config.json'
if (-not (Test-Path -LiteralPath $configPath)) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'config.json') -Destination $configPath }
$keyPath = Join-Path $privateDir 'clave.bin'
if (-not (Test-Path -LiteralPath $keyPath)) {
    Add-Type -AssemblyName System.Security
    $secure = Read-Host 'Clave de integración de la web (no es tu contraseña de usuario)' -AsSecureString
    $plain = [System.Net.NetworkCredential]::new('', $secure).Password
    if ($plain.Length -lt 32) { throw 'La clave debe tener al menos 32 caracteres' }
    $bytes = [Text.Encoding]::UTF8.GetBytes($plain)
    $encrypted = [Security.Cryptography.ProtectedData]::Protect($bytes, $null, [Security.Cryptography.DataProtectionScope]::LocalMachine)
    [IO.File]::WriteAllBytes($keyPath, $encrypted)
    [Array]::Clear($bytes, 0, $bytes.Length)
    $plain = $null
}
$psExe = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$action = New-ScheduledTaskAction -Execute $psExe -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $appDir 'supervisor.ps1') + '"')
$startup = New-ScheduledTaskTrigger -AtStartup
$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
$agentAction = New-ScheduledTaskAction -Execute $exe -Argument ('--root "' + $root + '"')
$agentSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $agentTask -Action $agentAction -Trigger @($startup,$repeat) -Principal $principal -Settings $agentSettings -Force | Out-Null
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($startup,$repeat) -Principal $principal -Settings $settings -Force | Out-Null
$commonStart = [Environment]::GetFolderPath('CommonStartup')
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path $commonStart 'Futuro Fichador.lnk'))
$shortcut.TargetPath = "$env:SystemRoot\System32\wscript.exe"
$shortcut.Arguments = '"' + (Join-Path $appDir 'indicador.vbs') + '"'
$shortcut.WindowStyle = 7
$shortcut.Save()
Start-ScheduledTask -TaskName $taskName
Start-ScheduledTask -TaskName $agentTask
Start-Process -FilePath "$env:SystemRoot\System32\wscript.exe" -ArgumentList ('"' + (Join-Path $appDir 'indicador.vbs') + '"') -WindowStyle Hidden
Write-Host 'Instalado para toda la PC. Garita no necesita administrador. El primer envío será dentro de 5 minutos.'
Write-Host 'Para reparar, volver a ejecutar Instalar.cmd. La cola y la configuración se conservan.'
Read-Host 'Enter para cerrar'
