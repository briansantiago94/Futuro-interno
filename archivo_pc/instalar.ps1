# Install only on the target PC, as an administrator. No WhatsApp sessions copied.
$ErrorActionPreference='Stop'
$principal=[Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $process=Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"'+$PSCommandPath+'"')) -PassThru
    $process.WaitForExit(); exit $process.ExitCode
}
try {
    $reader=Get-LocalUser -Name 'Santiago'
    $garita=Get-LocalUser -Name 'Garita'
    $users=@($reader,$garita)
    $dataRoot=Join-Path $env:ProgramData 'FuturoArchivo'
    $private=Join-Path $dataRoot 'privado'
    $configPath=Join-Path $dataRoot 'config.json'
    if (Test-Path -LiteralPath $configPath) {
        $previous=Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($previous.reader_sid -ne $reader.SID.Value) { throw 'Cambió el SID de Santiago. Conservar el archivo anterior antes de migrar.' }
    }
    $source=Join-Path $PSScriptRoot 'programa'
    foreach ($file in @('FuturoArchivo.exe','_internal\python312.dll','ZapFast-Futuro\zapfast.exe')) {
        if (-not (Test-Path -LiteralPath (Join-Path $source $file) -PathType Leaf)) { throw ('Falta '+$file+'. Extraer todo el ZIP.') }
    }
    $edition=Get-Content -LiteralPath (Join-Path $source 'ZapFast-Futuro\Futuro-edition.json') -Raw | ConvertFrom-Json
    $nativeHash=(Get-FileHash -LiteralPath (Join-Path $source 'ZapFast-Futuro\zapfast.exe') -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($nativeHash -ne $edition.sha256) { throw 'El ejecutable de ZapFast no pasó la validación del paquete.' }
    $profiles=@()
    foreach ($user in $users) {
        $key='Registry::HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\'+$user.SID.Value
        $profile=(Get-ItemProperty -LiteralPath $key -Name ProfileImagePath).ProfileImagePath
        $profile=[Environment]::ExpandEnvironmentVariables($profile)
        if (-not (Test-Path -LiteralPath $profile -PathType Container)) { throw ('Debe iniciar sesión una vez en Windows '+$user.Name) }
        $profiles+=$profile
    }
    New-Item -ItemType Directory -Path $private -Force | Out-Null
    & icacls.exe $dataRoot /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' ('*'+$reader.SID.Value+':(OI)(CI)F') ('*'+$garita.SID.Value+':(OI)(CI)RX') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron proteger los permisos del archivo' }
    & icacls.exe $private /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' ('*'+$reader.SID.Value+':(OI)(CI)F') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo restringir el archivo privado a Santiago/SYSTEM' }
    $programRoot=Join-Path $env:ProgramFiles 'Futuro Archivo'
    # Immutable version directories avoid overwriting DLLs/executables in use.
    $appHash=(Get-FileHash -LiteralPath (Join-Path $source 'FuturoArchivo.exe') -Algorithm SHA256).Hash.Substring(0,12)
    $destination=Join-Path $programRoot ($appHash+'-'+$nativeHash.Substring(0,12))
    foreach ($file in Get-ChildItem -LiteralPath $source -Recurse -File) {
        $relative=$file.FullName.Substring($source.Length).TrimStart('\')
        $target=Join-Path $destination $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        if ((Test-Path -LiteralPath $target) -and ((Get-FileHash -LiteralPath $target).Hash -eq (Get-FileHash -LiteralPath $file.FullName).Hash)) { continue }
        Copy-Item -LiteralPath $file.FullName -Destination $target -Force
    }
    $exe=Join-Path $destination 'FuturoArchivo.exe'
    $config=@{version=1;reader_sid=$reader.SID.Value;writer_sids=@($reader.SID.Value,$garita.SID.Value);profiles=$profiles;zapfast_path=(Join-Path $destination 'ZapFast-Futuro\zapfast.exe')}
    $config | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath ($configPath+'.tmp') -Encoding UTF8
    Move-Item -LiteralPath ($configPath+'.tmp') -Destination $configPath -Force
    $collector='Futuro Archivo - Recolector'
    if (Get-ScheduledTask -TaskName $collector -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $collector }
    $action=New-ScheduledTaskAction -Execute $exe -Argument '--collector'
    $system=New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
    $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $collector -Action $action -Trigger (New-ScheduledTaskTrigger -AtStartup) -Principal $system -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName $collector
    foreach ($user in $users) {
        $name='Futuro Archivo - '+$user.Name
        if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $name }
        $action=New-ScheduledTaskAction -Execute $exe -Argument '--watchdog'
        $principal=New-ScheduledTaskPrincipal -UserId $user.SID.Value -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $name -Action $action -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $user.SID.Value) -Principal $principal -Settings $settings -Force | Out-Null
        Start-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    }
    $shell=New-Object -ComObject WScript.Shell
    $shortcut=$shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Archivo local - Santiago.lnk'))
    $shortcut.TargetPath=$exe; $shortcut.Save()
    Write-Host 'Instalado. El archivo solo abre desde Windows Santiago. Captura desde ambas cuentas.'
    Write-Host 'La ventana de ZapFast puede estar cerrada. No cerrar sesión de Windows; requiere PC y conexión activas.'
} catch {
    Write-Host ('No se completó la instalación: '+$_.Exception.Message) -ForegroundColor Red
    Read-Host 'Presioná Enter para cerrar'; exit 1
}
