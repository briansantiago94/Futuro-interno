# Restringe los datos compartidos (base, clave de sesión, respaldos) a un grupo local.
# Antes cualquier miembro de BUILTIN\Users (incluidos usuarios de dominio) podía modificarlos.
param([Parameter(Mandatory = $true)][string]$DataDir)
$ErrorActionPreference = 'Stop'
$group = 'FuturoConstrucciones'

if (-not (Get-LocalGroup -Name $group -ErrorAction SilentlyContinue)) {
    New-LocalGroup -Name $group -Description 'Cuentas de Windows que usan Futuro Construcciones' | Out-Null
}

# Compatibilidad: las cuentas locales habilitadas que ya existen siguen teniendo acceso.
# Cuentas nuevas o de dominio se agregan a mano: net localgroup FuturoConstrucciones <usuario> /add
$members = @(Get-LocalUser | Where-Object { $_.Enabled } | ForEach-Object { $_.Name })
$console = (Get-CimInstance Win32_ComputerSystem).UserName
if ($console) { $members += $console }
$current = @(Get-LocalGroupMember -Group $group -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
foreach ($member in ($members | Sort-Object -Unique)) {
    $already = $current | Where-Object { $_ -eq $member -or $_ -like "*\$member" }
    if (-not $already) {
        try { Add-LocalGroupMember -Group $group -Member $member -ErrorAction Stop } catch { Write-Warning "No se agregó ${member}: $_" }
    }
}

$icacls = Join-Path $env:SystemRoot 'System32\icacls.exe'
# Sin herencia: SYSTEM y Administradores control total, el grupo modifica, nadie más.
& $icacls $DataDir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "${group}:(OI)(CI)M" /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls devolvió $LASTEXITCODE" }
& $icacls $DataDir /remove:g '*S-1-5-32-545' '*S-1-5-11' /T /C | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls devolvió $LASTEXITCODE al quitar BUILTIN\Users" }
