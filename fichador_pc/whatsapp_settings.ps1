param([string]$Root = (Join-Path $env:ProgramData 'FuturoFichador'))
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$ErrorActionPreference = 'Stop'
$configPath = Join-Path $Root 'whatsapp\config.json'
$bridgePath = Join-Path $env:LOCALAPPDATA 'FuturoFichador\zapfast-bridge\status.json'
$script:existing = $null
try { $script:existing = Get-Content -LiteralPath $configPath -Encoding UTF8 -Raw | ConvertFrom-Json } catch {}
$form = New-Object System.Windows.Forms.Form
$form.Text = 'Futuro - Envio diario por WhatsApp'
$form.ClientSize = New-Object System.Drawing.Size(660,485)
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'; $form.MaximizeBox = $false
$form.Font = New-Object System.Drawing.Font('Segoe UI',10)
function Add-Label($text,$y) {
    $label = New-Object System.Windows.Forms.Label
    $label.Text = $text; $label.Location = New-Object System.Drawing.Point(24,$y)
    $label.Size = New-Object System.Drawing.Size(610,27); $form.Controls.Add($label)
    return $label
}
Add-Label 'Historial COMPLETO del fichador - lunes a viernes' 20 | Out-Null
Add-Label 'Primero probar el DAT en ZKTeco. Incluye tambien sabados y domingos.' 48 | Out-Null
$enabled = New-Object System.Windows.Forms.CheckBox
$enabled.Text = 'Activar envio diario'; $enabled.Location = New-Object System.Drawing.Point(24,88)
$enabled.Size = New-Object System.Drawing.Size(260,28)
$enabled.Checked = [bool]$script:existing.enabled; $form.Controls.Add($enabled)
$open = New-Object System.Windows.Forms.Button
$open.Text = 'Abrir / vincular ZapFast Futuro'; $open.Location = New-Object System.Drawing.Point(24,128)
$open.Size = New-Object System.Drawing.Size(300,34); $form.Controls.Add($open)
$refresh = New-Object System.Windows.Forms.Button
$refresh.Text = 'Actualizar chats'; $refresh.Location = New-Object System.Drawing.Point(340,128)
$refresh.Size = New-Object System.Drawing.Size(200,34); $form.Controls.Add($refresh)
Add-Label 'Cuenta de WhatsApp conectada en este usuario' 179 | Out-Null
$accounts = New-Object System.Windows.Forms.ComboBox
$accounts.DropDownStyle='DropDownList'; $accounts.DisplayMember='label'
$accounts.Location=New-Object System.Drawing.Point(24,209);$accounts.Size=New-Object System.Drawing.Size(610,30)
$accounts.AccessibleName='Cuenta de WhatsApp';$form.Controls.Add($accounts)
Add-Label 'Unico chat destinatario' 251 | Out-Null
$chats = New-Object System.Windows.Forms.ComboBox
$chats.DropDownStyle='DropDownList';$chats.DisplayMember='label'
$chats.Location=New-Object System.Drawing.Point(24,281);$chats.Size=New-Object System.Drawing.Size(610,30)
$chats.AccessibleName='Chat destinatario';$form.Controls.Add($chats)
Add-Label 'Hora de envio (Argentina)' 326 | Out-Null
$hour = New-Object System.Windows.Forms.DateTimePicker
$hour.Format='Custom';$hour.CustomFormat='HH:mm';$hour.ShowUpDown=$true
$hour.Location=New-Object System.Drawing.Point(24,356);$hour.Size=New-Object System.Drawing.Size(120,30)
$hour.Value=[DateTime]::Today.AddHours(18);$hour.AccessibleName='Hora de envio'
if ($script:existing.time -match '^([0-9]{2}):([0-9]{2})$') { $hour.Value=[DateTime]::Today.AddHours([int]$Matches[1]).AddMinutes([int]$Matches[2]) }
$form.Controls.Add($hour)
$hint=Add-Label 'Si la hora de hoy ya paso, se enviara al activar. Nunca en fin de semana.' 399
$hint.Font=New-Object System.Drawing.Font('Segoe UI',9)
$save=New-Object System.Windows.Forms.Button
$save.Text='Guardar';$save.Location=New-Object System.Drawing.Point(414,439);$save.Size=New-Object System.Drawing.Size(105,32)
$form.Controls.Add($save)
$cancel=New-Object System.Windows.Forms.Button
$cancel.Text='Cerrar';$cancel.Location=New-Object System.Drawing.Point(531,439);$cancel.Size=New-Object System.Drawing.Size(105,32)
$form.Controls.Add($cancel);$cancel.add_Click({$form.Close()})
$local=New-Object System.Windows.Forms.Button
$local.Text='Abrir DAT local (sin enviar)';$local.Location=New-Object System.Drawing.Point(24,439);$local.Size=New-Object System.Drawing.Size(250,32)
$form.Controls.Add($local)
$local.add_Click({
    Start-Process -FilePath 'explorer.exe' -ArgumentList ('"'+(Join-Path $Root 'exportaciones')+'"')
})
$open.add_Click({
    Start-Process -FilePath (Join-Path $Root 'app\FuturoFichador.exe') -ArgumentList @('--root',('"'+$Root+'"'),'--whatsapp-open') -WindowStyle Hidden
})
$accounts.add_SelectedIndexChanged({
    $chats.Items.Clear()
    if ($accounts.SelectedItem) {
        foreach ($chat in $accounts.SelectedItem.account.chats) {
            $label=$chat.name+' - '+($chat.id -replace '@.*$','')
            $index=$chats.Items.Add([pscustomobject]@{label=$label;id=$chat.id;name=$chat.name})
            if ($script:existing.chat -eq $chat.id) { $chats.SelectedIndex=$index }
        }
    }
})
function Load-Chats {
    $accounts.Items.Clear()
    try {
        $state=Get-Content -LiteralPath $bridgePath -Encoding UTF8 -Raw | ConvertFrom-Json
        if ($state.bridge -ne 1 -or ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-$state.at) -gt 15) {throw 'Sin respuesta de ZapFast Futuro'}
        foreach ($account in $state.accounts) {
            if ($account.connected -and $account.phone) {
                $index=$accounts.Items.Add([pscustomobject]@{label=$account.phone;account=$account})
                if ($script:existing.phone -eq $account.phone) {$accounts.SelectedIndex=$index}
            }
        }
        if ($accounts.Items.Count -eq 1 -and $accounts.SelectedIndex -lt 0) {$accounts.SelectedIndex=0}
        if ($accounts.Items.Count -gt 0) {$hint.Text='Si la hora de hoy ya paso, se enviara al activar. Nunca en fin de semana.'}
        if ($accounts.Items.Count -eq 0) {$hint.Text='Abri ZapFast Futuro, vincula WhatsApp con el QR y actualiza los chats.'}
    } catch {$hint.Text='Abri ZapFast Futuro, vincula WhatsApp y pulsa Actualizar chats.'}
}
$refresh.add_Click({Load-Chats})
$save.add_Click({
    try {
        if (-not $enabled.Checked -and -not $script:existing) {$form.Close();return}
        if (-not $enabled.Checked -and $script:existing) {
            $cfg=$script:existing;$cfg.enabled=$false;$cfg.time=$hour.Value.ToString('HH:mm')
        } else {
            if (-not $accounts.SelectedItem -or -not $chats.SelectedItem) {throw 'Elegir cuenta y chat antes de activar.'}
            $cfg=[ordered]@{enabled=$true;time=$hour.Value.ToString('HH:mm');phone=$accounts.SelectedItem.account.phone;chat=$chats.SelectedItem.id;chat_name=$chats.SelectedItem.name;exe=(Join-Path $Root 'app\ZapFast-Futuro\zapfast.exe')}
        }
        $temp=$configPath+'.tmp'
        [IO.File]::WriteAllText($temp,($cfg | ConvertTo-Json -Depth 6),(New-Object Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $temp -Destination $configPath -Force
        $form.Close()
    } catch {[System.Windows.Forms.MessageBox]::Show($_.Exception.Message,'Futuro - Configuracion') | Out-Null}
})
Load-Chats
$form.ShowDialog() | Out-Null
$form.Dispose()
