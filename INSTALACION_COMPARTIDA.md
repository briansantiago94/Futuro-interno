# Instalación compartida local — 1.4.0

Garita y Santiago son cuentas de Windows de la misma PC. Una instalación global, datos comunes y sesiones individuales. La aplicación no abre puertos. No usar una carpeta SMB, UNC, sincronizada o una unidad de red para la base: [SQLite WAL requiere procesos en la misma máquina](https://www.sqlite.org/wal.html).

## Rutas y permisos

| Elemento | Ubicación |
|---|---|
| Programa | `C:\Program Files\FuturoConstrucciones` |
| Datos comunes | `C:\ProgramData\FuturoConstrucciones` |
| Base | `futuro_construcciones.db`, dentro de los datos comunes |
| Adjuntos, configuración, registros, respaldos | `media`, `config`, `logs`, `backups`, dentro de los datos comunes |
| Cookies y caché | `%APPDATA%\futuro-construcciones-desktop`, diferente en cada cuenta |
| Inventario de migración | `config\shared-migration.json` |

El instalador concede Modificar al grupo local Usuarios (`S-1-5-32-545`), heredable por archivos y subcarpetas, únicamente sobre la carpeta de datos. Los usuarios estándar no reciben escritura sobre Program Files. Las dos cuentas deben pertenecer a ese grupo. Los datos son accesibles a cuentas locales de confianza; para restringirlos a dos cuentas, un administrador puede sustituir el grupo Usuarios por un grupo dedicado.

Para revisar, sin cambiar permisos:

```powershell
icacls 'C:\ProgramData\FuturoConstrucciones'
icacls 'C:\Program Files\FuturoConstrucciones'
```

Se mantiene `appId = ar.com.futuroconstrucciones.gestion`, del que NSIS deriva el mismo GUID determinista. No cambiar esa identidad en futuras versiones. El instalador usa `perMachine: true`, elevación administrativa y ruta global sin selector. Referencia: [electron-builder NSIS](https://www.electron.build/v26/docs/nsis/).

## Instalación y migración

1. Cerrar Futuro en todas las cuentas, incluidas las sesiones desconectadas por cambio rápido de usuario. Conservar los respaldos y no desinstalar las copias anteriores.
2. Ejecutar `Futuro-Construcciones-Setup-1.4.0.exe` como administrador. Se revisan los perfiles registrados de Windows y se preparan los datos en ProgramData. Un perfil inaccesible bloquea la preparación: nunca equivale a una base ausente.
3. Con una sola base anterior válida, se crea un snapshot SQLite consistente y se incorporan sus adjuntos y configuración. Las bases originales permanecen intactas. Los snapshots se conservan en `backups\migracion\<lote>\<id>`.
4. Con varias bases anteriores, no se publica ninguna ni se usa la semilla. Al abrir la app se solicita elegir y confirmar el origen. No se fusionan registros; los otros respaldos permanecen separados.
5. Una base compartida existente sin inventario requiere confirmación explícita después de validar integridad y relaciones. Las aperturas siguientes conservan la base y su configuración.
6. Abrir expresamente el ejecutable de Program Files en cada cuenta. Un acceso directo antiguo puede seguir apuntando a AppData. Comparar últimos movimientos, remitos, usuarios y adjuntos.
7. Solo después de verificar ambas cuentas, retirar las instalaciones anteriores desde cada usuario, sin seleccionar ninguna opción de borrar datos. No volver a trabajar en esas copias: sus bases no son la compartida.

Las instalaciones antiguas por usuario se conservan durante la transición, deliberadamente. Las futuras actualizaciones globales reemplazan la misma instalación de Program Files. No operar simultáneamente versiones antiguas y nuevas.

## Actualización y tiempo real

- Cerrar todas las instancias antes de actualizar. El primer arranque guarda SQLite, `media.zip` y `config.zip` en `backups\antes-<version>-<fecha>` antes de aplicar migraciones.
- Cada motor mantiene un candado compartido durante su vida. La migración y la restauración requieren exclusividad. Una versión diferente no puede operar mientras haya otra abierta. Los candados se liberan por el sistema incluso tras un cierre abrupto; no borrar sus archivos manualmente.
- SQLite usa WAL, `busy_timeout=30000`, sincronización FULL y transacciones IMMEDIATE. Las copias usan su API de backup; nunca se copia directamente la base activa.
- Cada segundo se consulta `PRAGMA data_version` en una conexión persistente. Los cambios de otro motor muestran un aviso. Se bloquean los envíos obsoletos y se recarga la pantalla automáticamente, descartando ediciones pendientes.
- Restauración de Emergencia permite elegir una copia. La instancia actual libera su motor; si la otra cuenta sigue abierta, se rechaza la restauración sin cambiar datos. También se mantiene el mantenimiento por consola.

### Prueba de aceptación en la PC de destino

1. Abrir el programa de Program Files como Garita y guardar una salida de prueba.
2. Cambiar a Santiago manteniendo Garita abierta; abrir el mismo programa y comprobar la salida.
3. Dejar un formulario escrito sin guardar en Santiago. Guardar otro cambio en Garita. Al volver a Santiago, comprobar la recarga automática y el descarte del formulario pendiente.
4. Guardar registros distintos desde ambas cuentas y comprobar que estén ambos. Cerrar y reabrir; revisar datos y adjuntos.
5. Verificar sesiones independientes y uso sin permisos administrativos.

Los ensayos automáticos usan datos descartables. La prueba con las dos cuentas reales y la elevación del instalador debe completarse en la PC de destino.

## Respaldo completo

Cerrar la app en todas las cuentas. En PowerShell:

```powershell
$motor = 'C:\Program Files\FuturoConstrucciones\resources\backend\runtime\futuro-backend\futuro-backend.exe'
$datos = 'C:\ProgramData\FuturoConstrucciones'
$copia = 'F:\RespaldosFuturo\' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $motor --snapshot-data $copia --data-dir $datos
if ($LASTEXITCODE -ne 0) { throw 'No se completó el respaldo' }
```

El destino debe ser una carpeta nueva. Incluye SQLite, `media`, `config` y manifiesto con hashes. No copiar la base activa manualmente ni sincronizar la carpeta compartida.

Para copiar solo SQLite mientras la app está abierta:

```powershell
& $motor --backup-data 'F:\RespaldosFuturo\base-consistente.db' --data-dir $datos
```

Esta última copia no incluye adjuntos ni configuración.

## Restauración y reversión

Cerrar todas las sesiones. Usar la misma versión o una posterior:

```powershell
$motor = 'C:\Program Files\FuturoConstrucciones\resources\backend\runtime\futuro-backend\futuro-backend.exe'
$datos = 'C:\ProgramData\FuturoConstrucciones'
$origen = 'F:\RespaldosFuturo\20261106-160000' # sustituir por una carpeta de respaldo real
& $motor --restore-data $origen --data-dir $datos
if ($LASTEXITCODE -ne 0) { throw 'No se completó la restauración; revisar el respaldo previo' }
```

Se verifican hashes, integridad y relaciones antes de cambiar datos. Primero se genera un respaldo completo en `backups\antes-restaurar-<fecha>`. Ante un error se intenta recuperar automáticamente ese estado. Un corte de energía deja `.restore-in-progress.json`, que indica el respaldo previo y bloquea la apertura hasta ejecutar la recuperación con ese origen.

También se acepta un `.db` para restaurar solo SQLite mediante su API. Para un respaldo anterior a una actualización, su `.db` puede restaurarse así; recuperar `media.zip` y `config.zip` con todas las sesiones cerradas. Preferir snapshots completos para restaurar base, adjuntos y configuración juntos.

Para revertir la transición inicial, cerrar todas las sesiones, guardar un snapshot completo de ProgramData y volver a la instalación anterior con su base original de AppData. La base original no contiene los cambios posteriores realizados en la compartida: conservarlos y revisar las diferencias antes de decidir el retorno. No apuntar una versión antigua a la base compartida ni fusionar archivos SQLite manualmente.

## Compatibilidad y código

Se retiraron el perfil remoto, sus comandos, dependencias exclusivas, plantillas y pruebas específicas. Las pruebas locales se conservan. Las columnas y migraciones históricas permanecen por compatibilidad: no habilitan funciones externas.

El código anterior se preservó fuera del proyecto, en `F:\Futuro interno - Claudio Mejorado\Respaldo codigo antes de datos compartidos.zip`. Las plantillas NSIS locales proceden de electron-builder 26.15.3 y deben revisarse al actualizar esa dependencia.

La política vigente de retención, purga y restauración está en `RESPALDOS_Y_CONCURRENCIA_1.4.0.md`. Esta política sustituye los respaldos heredados de versiones anteriores.

## Permisos de la carpeta compartida (desde 2026-12-09)

La carpeta `C:\ProgramData\FuturoConstrucciones` (base, clave de sesión, respaldos) ya no es modificable por todos los usuarios de Windows. El instalador crea el grupo local **FuturoConstrucciones**, agrega las cuentas locales habilitadas que existen al instalar y la cuenta con sesión abierta, y deja acceso sólo a ese grupo, a SYSTEM y a Administradores.

Para habilitar una cuenta creada después (o una cuenta de dominio), desde una consola de administrador:

```powershell
net localgroup FuturoConstrucciones <usuario> /add
```

La cuenta debe cerrar sesión y volver a entrar para que el cambio aplique.
