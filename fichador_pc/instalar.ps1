# Run once as administrator on the clock PC, never on the development PC.
$ErrorActionPreference = 'Stop'
function Stop-FichadorWorker([string]$ExePath) {
    $processName = [IO.Path]::GetFileName($ExePath)
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        $workers = @(Get-CimInstance Win32_Process -Filter ("Name='" + $processName + "'") | Where-Object { $_.ExecutablePath -eq $ExePath })
        if ($workers.Count -eq 0) { return }
        foreach ($worker in $workers) {
            # Parent/child processes can disappear together after stopping the task.
            Stop-Process -Id $worker.ProcessId -Force -ErrorAction SilentlyContinue
        }
        Start-Sleep -Milliseconds 250
    }
    throw ($processName + ' sigue abierto. Reiniciar Windows y volver a ejecutar el instalador.')
}
function Stop-FichadorIndicator([string]$ScriptPath) {
    $pattern = '(?i)-File\s+"?' + [Regex]::Escape($ScriptPath) + '"?(?:\s|$)'
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        $indicators = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine -match $pattern })
        if ($indicators.Count -eq 0) { return }
        foreach ($indicator in $indicators) { Stop-Process -Id $indicator.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Milliseconds 250
    }
    throw 'No se pudo cerrar el indicador anterior.'
}
function Copy-FichadorFile([string]$Source, [string]$Destination) {
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        try { Copy-Item -LiteralPath $Source -Destination $Destination -Force -ErrorAction Stop; return }
        catch [System.IO.IOException], [System.UnauthorizedAccessException] {
            if ($attempt -eq 19) { throw }
            Start-Sleep -Milliseconds 250
        }
    }
}
function Remove-HoraFichadorAnterior {
    # El programa de hora separado (FuturoHoraFichador) queda reemplazado por el agente:
    # se borra de todas las cuentas para que no haya dos programas ajustando el reloj.
    $profileList = 'Registry::HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList'
    $profiles = @(Get-ChildItem -LiteralPath $profileList -ErrorAction SilentlyContinue | ForEach-Object {
        [Environment]::ExpandEnvironmentVariables((Get-ItemProperty -LiteralPath $_.PSPath -Name ProfileImagePath -ErrorAction SilentlyContinue).ProfileImagePath)
    } | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) })
    $folders = @($profiles | ForEach-Object { Join-Path $_ 'AppData\Local\FuturoHoraFichador' })
    # Primero el acceso de inicio, después el testigo (que reabre el programa) y el programa.
    foreach ($profilePath in $profiles) {
        $startup = Join-Path $profilePath 'AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup\Futuro Reloj Fichador.vbs'
        if (Test-Path -LiteralPath $startup) { Remove-Item -LiteralPath $startup -Force }
    }
    $common = Join-Path ([Environment]::GetFolderPath('CommonStartup')) 'Futuro Reloj Fichador.vbs'
    if (Test-Path -LiteralPath $common) { Remove-Item -LiteralPath $common -Force }
    for ($attempt = 0; $attempt -lt 3; $attempt++) {
        $old = @(Get-CimInstance Win32_Process | Where-Object {
            ($_.ExecutablePath -and $_.ExecutablePath -match '(?i)\\AppData\\Local\\FuturoHoraFichador\\') -or
            ($_.CommandLine -and $_.CommandLine -match '(?i)\\FuturoHoraFichador\\') -or
            ($_.Name -ieq 'FuturoHoraFichador.exe')
        })
        if ($old.Count -eq 0) { break }
        foreach ($p in $old) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Seconds 1
    }
    foreach ($folder in $folders) {
        if (Test-Path -LiteralPath $folder) {
            Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue
            if (Test-Path -LiteralPath $folder) { Write-Host ('No se pudo borrar ' + $folder + '; se reintenta en la proxima instalacion.') }
        }
    }
}
function Install-ArchivoWhatsApp([string]$ZapfastPath) {
    # Archivo de WhatsApp (ex PR #17): copia cifrada de lo que recibe ZapFast en Garita y Santiago,
    # incluidos los mensajes borrados. Solo Santiago puede abrirla. El agente SYSTEM la recolecta.
    $reader = Get-LocalUser -Name 'Santiago' -ErrorAction SilentlyContinue
    $garita = Get-LocalUser -Name 'Garita' -ErrorAction SilentlyContinue
    if (-not $reader -or -not $garita) { Write-Host 'Archivo de WhatsApp: no se activa (faltan las cuentas Santiago y Garita).'; return }
    $profiles = @()
    foreach ($user in @($reader, $garita)) {
        $key = 'Registry::HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\' + $user.SID.Value
        $profilePath = [Environment]::ExpandEnvironmentVariables((Get-ItemProperty -LiteralPath $key -Name ProfileImagePath -ErrorAction SilentlyContinue).ProfileImagePath)
        if (-not $profilePath -or -not (Test-Path -LiteralPath $profilePath -PathType Container)) {
            Write-Host ('Archivo de WhatsApp: no se activa hasta que ' + $user.Name + ' inicie sesion una vez en Windows.'); return
        }
        $profiles += $profilePath
    }
    $dataRoot = Join-Path $env:ProgramData 'FuturoArchivo'
    $private = Join-Path $dataRoot 'privado'
    $configPath = Join-Path $dataRoot 'config.json'
    if (Test-Path -LiteralPath $configPath) {
        $previous = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($previous.reader_sid -ne $reader.SID.Value) { throw 'Cambio el SID de Santiago. Conservar el archivo anterior antes de migrar.' }
    }
    New-Item -ItemType Directory -Path $private -Force | Out-Null
    & icacls.exe $dataRoot /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' ('*' + $reader.SID.Value + ':(OI)(CI)F') ('*' + $garita.SID.Value + ':(OI)(CI)RX') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron proteger los permisos del archivo de WhatsApp' }
    & icacls.exe $private /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' ('*' + $reader.SID.Value + ':(OI)(CI)F') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo restringir el archivo de WhatsApp a Santiago' }
    $config = @{version=1; reader_sid=$reader.SID.Value; writer_sids=@($reader.SID.Value, $garita.SID.Value); profiles=$profiles; zapfast_path=$ZapfastPath}
    $config | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath ($configPath + '.tmp') -Encoding UTF8
    Move-Item -LiteralPath ($configPath + '.tmp') -Destination $configPath -Force
    # Lo instalado por separado antes (tareas, accesos y programa) queda reemplazado por el fichador.
    foreach ($name in @('Futuro Archivo - Recolector', 'Futuro Archivo - Santiago', 'Futuro Archivo - Garita')) {
        if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
            Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
        }
    }
    $oldProgram = Join-Path $env:ProgramFiles 'Futuro Archivo'
    if (Test-Path -LiteralPath $oldProgram) {
        $prefix = $oldProgram.TrimEnd('\') + '\'
        Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Seconds 2
        Remove-Item -LiteralPath $oldProgram -Recurse -Force -ErrorAction SilentlyContinue
    }
    $oldShortcut = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Archivo local - Santiago.lnk'
    if (Test-Path -LiteralPath $oldShortcut) { Remove-Item -LiteralPath $oldShortcut -Force }
    Write-Host 'Archivo de WhatsApp activo: captura en Garita y Santiago; se abre desde el indicador, solo en Santiago.'
}
$pauseWindow = $true
$exitCode = 0
$stage = 'Solicitar permisos de administrador'
$restoreTasks = @()
$updateMarker = $null
try {
$identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $child = Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"' + $PSCommandPath + '"')) -PassThru
    # Wait for the installer itself, not for its persistent indicator descendants.
    $child.WaitForExit()
    $pauseWindow = $false
    exit $child.ExitCode
}
$stage = 'Comprobar archivos del ZIP'
foreach ($file in @('FuturoFichador.exe','supervisor.ps1','indicador.ps1','indicador.vbs','whatsapp_settings.ps1','config.json','ZapFast-Futuro\zapfast.exe','ZapFast-Futuro\vcruntime140.dll','ZapFast-Futuro\Futuro-edition.json')) {
    if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot $file) -PathType Leaf)) {
        throw ('Falta ' + $file + '. Extraer todo el ZIP en una carpeta antes de ejecutar Instalar.cmd.')
    }
}
$stage = 'Preparar carpetas y permisos'
$root = Join-Path $env:ProgramData 'FuturoFichador'
$appDir = Join-Path $root 'app'
$privateDir = Join-Path $root 'privado'
$statusDir = Join-Path $root 'estado'
$exportDir = Join-Path $root 'exportaciones'
$whatsappDir = Join-Path $root 'whatsapp'
foreach ($dir in @($root, $appDir, $privateDir, $statusDir, $exportDir, $whatsappDir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
# Numeric SIDs work on Spanish Windows. Regular users cannot modify executable code or secrets.
& icacls.exe $root /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)RX' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron proteger los permisos' }
& icacls.exe $privateDir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron proteger la cola y clave' }
& icacls.exe $whatsappDir /grant:r '*S-1-5-32-545:(OI)(CI)M' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'No se pudo habilitar la configuracion compartida de WhatsApp' }
$exe = Join-Path $appDir 'FuturoFichador.exe'
$taskName = 'Futuro Fichador - Supervisor'
$agentTask = 'Futuro Fichador - Agente'
$stage = 'Cerrar el agente anterior'
foreach ($name in @($taskName, $agentTask)) {
    $oldTask = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($oldTask) {
        if ($oldTask.State -ne 'Disabled') { $restoreTasks += $name }
        Disable-ScheduledTask -TaskName $name | Out-Null
        Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    }
}
$stage = 'Pausar indicadores durante la actualizacion'
$updateMarker = Join-Path $root 'actualizando.lock'
[IO.File]::WriteAllText($updateMarker, 'Actualizacion en curso')
# Existing VBS watchdogs reopen this script, which waits until copying finishes.
Copy-FichadorFile -Source (Join-Path $PSScriptRoot 'indicador.ps1') -Destination (Join-Path $appDir 'indicador.ps1')
Stop-FichadorIndicator -ScriptPath (Join-Path $appDir 'indicador.ps1')
Stop-FichadorWorker -ExePath $exe
$stage = 'Cerrar ZapFast Futuro anterior'
Stop-FichadorWorker -ExePath (Join-Path $appDir 'ZapFast-Futuro\zapfast.exe')
$stage = 'Copiar el programa actualizado'
foreach ($file in @('FuturoFichador.exe','supervisor.ps1','indicador.ps1','indicador.vbs','whatsapp_settings.ps1')) {
    Copy-FichadorFile -Source (Join-Path $PSScriptRoot $file) -Destination (Join-Path $appDir $file)
}
$stage = 'Copiar ZapFast Futuro'
$zapDir = Join-Path $appDir 'ZapFast-Futuro'
New-Item -ItemType Directory -Path $zapDir -Force | Out-Null
foreach ($file in @('zapfast.exe','vcruntime140.dll','Futuro-edition.json','LICENSE','THIRD-PARTY-NOTICES.md','zapfast-portable.txt')) {
    Copy-FichadorFile -Source (Join-Path $PSScriptRoot ('ZapFast-Futuro\'+$file)) -Destination (Join-Path $zapDir $file)
}
$configPath = Join-Path $privateDir 'config.json'
$stage = 'Conservar configuracion y clave'
if (-not (Test-Path -LiteralPath $configPath)) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'config.json') -Destination $configPath }
$keyPath = Join-Path $privateDir 'clave.bin'
if (-not (Test-Path -LiteralPath $keyPath)) {
    Add-Type -AssemblyName System.Security
    $secure = Read-Host 'Clave web opcional (Enter para usar solo WhatsApp; no es tu contrasena)' -AsSecureString
    $plain = [System.Net.NetworkCredential]::new('', $secure).Password
    if ($plain.Length -gt 0 -and $plain.Length -lt 32) { throw 'La clave debe tener al menos 32 caracteres' }
    if ($plain.Length -ge 32) {
    $bytes = [Text.Encoding]::UTF8.GetBytes($plain)
    $encrypted = [Security.Cryptography.ProtectedData]::Protect($bytes, $null, [Security.Cryptography.DataProtectionScope]::LocalMachine)
    [IO.File]::WriteAllBytes($keyPath, $encrypted)
    [Array]::Clear($bytes, 0, $bytes.Length)
    $plain = $null
    }
}
$stage = 'Quitar el programa de hora anterior'
Remove-HoraFichadorAnterior
$stage = 'Configurar archivo de WhatsApp'
Install-ArchivoWhatsApp -ZapfastPath (Join-Path $zapDir 'zapfast.exe')
$psExe = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$stage = 'Configurar tareas de inicio automatico'
$action = New-ScheduledTaskAction -Execute $psExe -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $appDir 'supervisor.ps1') + '"')
$startup = New-ScheduledTaskTrigger -AtStartup
$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
$agentAction = New-ScheduledTaskAction -Execute $exe -Argument ('--root "' + $root + '"')
$agentSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $agentTask -Action $agentAction -Trigger @($startup,$repeat) -Principal $principal -Settings $agentSettings -Force | Out-Null
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($startup,$repeat) -Principal $principal -Settings $settings -Force | Out-Null
$stage = 'Crear indicador e iniciar el agente'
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
Write-Host 'Instalado para toda la PC. Garita no necesita administrador. Configura el chat y la hora desde el indicador.'
Write-Host 'WhatsApp funciona sin Vercel. El envio web, si esta configurado, inicia a los cinco minutos.'
Write-Host 'Para reparar, volver a ejecutar Instalar.cmd. La cola y la configuración se conservan.'
} catch {
    $exitCode = 1
    $errorFile = Join-Path $env:TEMP 'Futuro-Fichador-instalacion-error.txt'
    $details = @(('Etapa: ' + $stage), ('Error: ' + $_.Exception.Message), ('Ubicacion: ' + $_.InvocationInfo.PositionMessage))
    try { $details | Set-Content -LiteralPath $errorFile -Encoding UTF8 } catch {}
    Write-Host ('No se completo la instalacion. Etapa: ' + $stage) -ForegroundColor Red
    Write-Host ($details -join "`n") -ForegroundColor Red
    Write-Host ('Registro del error: ' + $errorFile)
} finally {
    if ($updateMarker -and (Test-Path -LiteralPath $updateMarker)) { Remove-Item -LiteralPath $updateMarker -Force -ErrorAction SilentlyContinue }
    foreach ($name in $restoreTasks) { Enable-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue | Out-Null }
    if ($pauseWindow) { Read-Host 'Presiona Enter para cerrar esta ventana' | Out-Null }
}
exit $exitCode
