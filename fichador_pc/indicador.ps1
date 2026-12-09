Add-Type -AssemblyName System.Windows.Forms
$updateRoot = Join-Path $env:ProgramData 'FuturoFichador'
while (Test-Path -LiteralPath (Join-Path $updateRoot 'actualizando.lock')) { Start-Sleep -Milliseconds 500 }
Add-Type -AssemblyName System.Drawing
$mutex = New-Object System.Threading.Mutex($false, 'Local\FuturoFichadorIndicador')
$ownsMutex = $false
try { $ownsMutex = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $ownsMutex = $true }
if (-not $ownsMutex) { exit 2 }
$root = Join-Path $env:ProgramData 'FuturoFichador'
$icon = New-Object System.Windows.Forms.NotifyIcon
$icon.Visible = $true
$icon.Icon = [System.Drawing.SystemIcons]::Information
$icon.Text = 'Fichador: iniciando'
$menu = New-Object System.Windows.Forms.ContextMenuStrip
$detail = $menu.Items.Add('Ver estado')
$waSettings = $menu.Items.Add('Configurar WhatsApp')
$waSettings.add_Click({
    Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"'+(Join-Path $root 'app\whatsapp_settings.ps1')+'"'))
})
$script:waLaunch=0
$script:waNotice=''
$script:waSummary='WhatsApp: sin configurar'
$send = $menu.Items.Add('Enviar fichadas a la web')
$send.add_Click({
    try {
        $signal = [System.Threading.EventWaitHandle]::OpenExisting('Global\FuturoFichadorEnviar', [System.Security.AccessControl.EventWaitHandleRights]::Modify)
        try { $signal.Set() | Out-Null } finally { $signal.Dispose() }
        $send.Enabled = $false
        $icon.ShowBalloonTip(4000, 'Futuro - Fichador', 'Se solicitó comprobar la web y enviar todas las pendientes.', [System.Windows.Forms.ToolTipIcon]::Info)
    } catch {
        [System.Windows.Forms.MessageBox]::Show('No se pudo contactar al agente. Esperá su recuperación automática y volvé a intentar.', 'Futuro - Fichador') | Out-Null
    }
})
# Archivo de WhatsApp: la opción solo aparece para la cuenta lectora (Santiago).
$archiveConfig = $null
try { $archiveConfig = Get-Content -LiteralPath (Join-Path $env:ProgramData 'FuturoArchivo\config.json') -Encoding UTF8 -Raw | ConvertFrom-Json } catch {}
if ($archiveConfig -and $archiveConfig.reader_sid -eq [Security.Principal.WindowsIdentity]::GetCurrent().User.Value) {
    $archive = $menu.Items.Add('Archivo de WhatsApp')
    $archive.add_Click({
        Start-Process -FilePath (Join-Path $root 'app\FuturoFichador.exe') -ArgumentList @('--root',('"'+$root+'"'),'--archivo')
    })
}
$web = $menu.Items.Add('Abrir Asistencia')
$web.add_Click({ Start-Process 'https://futurogarita.vercel.app/asistencia/' })
$script:summary = 'Esperando al proceso de sincronización.'
$detail.add_Click({ [System.Windows.Forms.MessageBox]::Show($script:summary, 'Futuro - Fichador') })
$icon.add_DoubleClick({ [System.Windows.Forms.MessageBox]::Show($script:summary, 'Futuro - Fichador') })
$icon.ContextMenuStrip = $menu
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 5000
$timer.add_Tick({
    if (Test-Path -LiteralPath (Join-Path $root 'actualizando.lock')) { return }
    try {
        $waPath=Join-Path $env:LOCALAPPDATA 'FuturoFichador\whatsapp-estado.json'
        $wa=Get-Content -LiteralPath $waPath -Encoding UTF8 -Raw | ConvertFrom-Json
        $waAge=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-[double]$wa.heartbeat
        $script:waSummary='WhatsApp: '+$wa.status
    } catch {$waAge=999;$wa=$null}
    if ($waAge -gt 90 -and ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-$script:waLaunch) -gt 60) {
        $script:waLaunch=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        Start-Process -FilePath (Join-Path $root 'app\FuturoFichador.exe') -ArgumentList @('--root',('"'+$root+'"'),'--whatsapp-worker') -WindowStyle Hidden
    }
    if ($wa -and $wa.alert -and $wa.alert -ne $script:waNotice) {
        $script:waNotice=$wa.alert
        [System.Windows.Forms.MessageBox]::Show(($wa.alert+"`n`nUsa Configurar WhatsApp > Abrir / vincular ZapFast Futuro para mostrar el QR."),'Futuro - WhatsApp pendiente',[System.Windows.Forms.MessageBoxButtons]::OK,[System.Windows.Forms.MessageBoxIcon]::Warning) | Out-Null
    }
    try {
        $s = Get-Content -LiteralPath (Join-Path $root 'estado\estado.json') -Encoding UTF8 -Raw | ConvertFrom-Json
        $age = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [double]$s.heartbeat
        if ($age -gt 90) { throw 'El proceso no responde. Windows intentará recuperarlo automáticamente.' }
        $label = 'Funcionando'
        $send.Enabled = -not [bool]$s.sending
        $send.Text = if ($s.sending) { 'Enviando fichadas a la web…' } else { 'Enviar fichadas a la web' }
        $icon.Icon = [System.Drawing.SystemIcons]::Information
        $readAge = 999999
        if ($s.last_read) { $readAge = ([DateTimeOffset]::UtcNow - [DateTimeOffset]::Parse($s.last_read)).TotalSeconds }
        if ($s.clock_error -or $s.web_error -or $readAge -gt 60) { $label = 'Revisar conexión'; $icon.Icon = [System.Drawing.SystemIcons]::Error }
        elseif ([int]$s.pending -gt 0) { $label = 'Fichadas pendientes'; $icon.Icon = [System.Drawing.SystemIcons]::Warning }
        elseif ($s.time_error) { $label = 'Revisar hora del reloj'; $icon.Icon = [System.Drawing.SystemIcons]::Warning }
        if ($s.sending) { $label = 'Enviando fichadas' }
        $text = 'Fichador: ' + $label
        $icon.Text = $text.Substring(0, [Math]::Min($text.Length, 63))
        $script:summary = "Estado: $label`nPendientes web: $($s.pending)`nÚltima lectura: $($s.last_read)`nÚltimo envío web confirmado: $($s.last_send)`n$($s.clock_error)`n$($s.web_error)`n$($s.export_error)`n$($s.last_result)`nHora del reloj: $(if ($s.time_error) { $s.time_error } elseif ($s.time_result) { $s.time_result } else { 'pendiente de la primera comprobación' })`n`n$script:waSummary`n`nConsulta cada 10 segundos. Envíos web cada 5 minutos, solo con novedades. Clic derecho > Enviar fichadas a la web permite enviarlas ahora."
    } catch {
        $send.Enabled = $true
        $send.Text = 'Enviar fichadas a la web'
        $icon.Icon = [System.Drawing.SystemIcons]::Error
        $icon.Text = 'Fichador: esperando recuperación'
        $script:summary = 'No hay señal reciente del proceso. El supervisor de Windows lo verifica cada minuto. Si persiste, ingresar como Santiago y ejecutar Reparar.'
    }
})
$timer.Start()
try { [System.Windows.Forms.Application]::Run() } finally { $timer.Dispose(); $icon.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() }
