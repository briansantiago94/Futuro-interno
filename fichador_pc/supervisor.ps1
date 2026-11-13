$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramData 'FuturoFichador'
$exe = Join-Path $root 'app\FuturoFichador.exe'
$agentTask = 'Futuro Fichador - Agente'
$worker = @(Get-CimInstance Win32_Process -Filter "Name='FuturoFichador.exe'" | Where-Object {
    $_.ExecutablePath -eq $exe -and $_.CommandLine -notmatch '--whatsapp-(worker|open)(?:\s|$)'
})
$state = $null
try { $state = Get-Content -LiteralPath (Join-Path $root 'estado\estado.json') -Raw | ConvertFrom-Json } catch {}
$now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$stale = $state -and ($now - [double]$state.heartbeat) -gt 180
if (-not $state -and $worker.Count -gt 0) { $stale = ((Get-Date) - $worker[0].CreationDate).TotalSeconds -gt 180 }
if ($worker.Count -gt 0 -and $stale) {
    Stop-ScheduledTask -TaskName $agentTask -ErrorAction SilentlyContinue
    foreach ($p in $worker) {
        # Only terminate this installation's executable, never arbitrary status PIDs.
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
    $worker = @()
}
if ($worker.Count -eq 0) {
    Start-ScheduledTask -TaskName $agentTask
}
