**Reproducción local de la auditoría**

Ejecutar desde PowerShell. Estos comandos crean un entorno y datos temporales; no apuntar FUTURO_DATA_DIR a una instalación real. No necesitan iniciar un servidor ni contactar proveedores de IA. Las descargas de dependencias y los auditores de paquetes sí requieren internet.

```powershell
$repoRoot = 'F:\Futuro interno - Claudio Mejorado\Futuro interno'
Set-Location -LiteralPath $repoRoot
$evidenceRoot = Join-Path $repoRoot 'auditoria\2026-10-18'
$auditRoot = Join-Path $env:TEMP ('futuro-audit-' + [guid]::NewGuid().ToString('N'))
py -3.12 -m venv (Join-Path $auditRoot 'venv')
$auditPython = Join-Path $auditRoot 'venv\Scripts\python.exe'
& $auditPython -m pip install -r (Join-Path $evidenceRoot 'requirements-audit.txt')
$env:FUTURO_DATA_DIR = Join-Path $auditRoot 'datos'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:DJANGO_SETTINGS_MODULE = 'porteria.settings'
$env:DJANGO_DEBUG = 'True'
$env:PYTHONPATH = "$evidenceRoot;$repoRoot"
& $auditPython manage.py test flota --noinput
& $auditPython manage.py test audit_observations --noinput
& $auditPython (Join-Path $evidenceRoot 'audit_files_probe.py')
& $auditPython manage.py check --deploy
& $auditPython manage.py makemigrations --check --dry-run --noinput
node desktop/scripts/test-redirects.js
node desktop/scripts/test-departure-km.js
```

`audit_observations` verifica **riesgos pendientes**. Sus ocho comprobaciones aprobadas significan que los comportamientos inseguros o de rendimiento observados siguen siendo reproducibles. Las diez pruebas permanentes de `flota.test_audit_security` verifican, en cambio, los controles corregidos. Los datos, cookies y claves de prueba son sintéticos; no se imprimen cookies ni contraseñas.

`audit_files_probe.py` crea un CSV de prueba, comprueba descarga anónima con DEBUG y descomprime solo 1 MiB. Calcula un índice de columna fuera de rango sin asignar la lista correspondiente. No es una prueba de estrés.

Las pruebas se ejecutaron con Python 3.12.10 y dependencias detalladas en `requirements-audit.txt`. No se instaló Node/Electron ni se generó instalador. Las bases temporales de Django fueron creadas y destruidas por su ejecutor. Los archivos sintéticos del script separado quedan en el directorio temporal elegido.

Evidencias: `baseline-tests.txt` (232), `final-tests.txt` (242), `observations.txt` (8 riesgos), `javascript-tests.txt` (6), `files-probe.json`, `ai-before.json`, `regression-before.txt`, `reset-before.txt`, `permissions-after.txt`, verificaciones de despliegue y auditorías de dependencias. Las advertencias y los fallos previos se conservaron deliberadamente.

Las auditorías de paquetes cambian con el tiempo. `pip-audit-runtime.json` describe el entorno temporal, no un servidor desplegado. `pip-audit-bundled.json` consultó únicamente Django 5.2.17 sin dependencias; no certifica todo el ejecutable. `npm-audit.json` describe el lockfile, sin haber instalado ni ejecutado esos paquetes.

`originales` contiene copias anteriores de los cinco archivos existentes editados. `cambios.patch` permite revisar esos cambios y la nueva prueba. No aplicar una reversión automática sobre futuras modificaciones. No hay historial Git disponible.
