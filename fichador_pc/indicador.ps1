Add-Type -AssemblyName System.Windows.Forms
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
$send = $menu.Items.Add('Enviar fichadas')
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
$web = $menu.Items.Add('Abrir Asistencia')
$web.add_Click({ Start-Process 'https://futurogarita.vercel.app/asistencia/' })
$script:summary = 'Esperando al proceso de sincronización.'
$detail.add_Click({ [System.Windows.Forms.MessageBox]::Show($script:summary, 'Futuro - Fichador') })
$icon.add_DoubleClick({ [System.Windows.Forms.MessageBox]::Show($script:summary, 'Futuro - Fichador') })
$icon.ContextMenuStrip = $menu
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 5000
$timer.add_Tick({
    try {
        $s = Get-Content -LiteralPath (Join-Path $root 'estado\estado.json') -Encoding UTF8 -Raw | ConvertFrom-Json
        $age = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [double]$s.heartbeat
        if ($age -gt 90) { throw 'El proceso no responde. Windows intentará recuperarlo automáticamente.' }
        $label = 'Funcionando'
        $send.Enabled = -not [bool]$s.sending
        $send.Text = if ($s.sending) { 'Enviando fichadas…' } else { 'Enviar fichadas' }
        $icon.Icon = [System.Drawing.SystemIcons]::Information
        $readAge = 999999
        if ($s.last_read) { $readAge = ([DateTimeOffset]::UtcNow - [DateTimeOffset]::Parse($s.last_read)).TotalSeconds }
        if ($s.clock_error -or $s.web_error -or $readAge -gt 60) { $label = 'Revisar conexión'; $icon.Icon = [System.Drawing.SystemIcons]::Error }
        elseif ([int]$s.pending -gt 0) { $label = 'Fichadas pendientes'; $icon.Icon = [System.Drawing.SystemIcons]::Warning }
        if ($s.sending) { $label = 'Enviando fichadas' }
        $text = 'Fichador: ' + $label
        $icon.Text = $text.Substring(0, [Math]::Min($text.Length, 63))
        $script:summary = "Estado: $label`nPendientes: $($s.pending)`nÚltima lectura: $($s.last_read)`nÚltimo envío confirmado: $($s.last_send)`n$($s.clock_error)`n$($s.web_error)`n$($s.last_result)`n`nConsulta cada 10 segundos. Envíos cada 5 minutos, solo con novedades. Clic derecho > Enviar fichadas permite enviarlas ahora."
    } catch {
        $send.Enabled = $true
        $send.Text = 'Enviar fichadas'
        $icon.Icon = [System.Drawing.SystemIcons]::Error
        $icon.Text = 'Fichador: esperando recuperación'
        $script:summary = 'No hay señal reciente del proceso. El supervisor de Windows lo verifica cada minuto. Si persiste, ingresar como Santiago y ejecutar Reparar.'
    }
})
$timer.Start()
try { [System.Windows.Forms.Application]::Run() } finally { $timer.Dispose(); $icon.Dispose(); $mutex.ReleaseMutex(); $mutex.Dispose() }
