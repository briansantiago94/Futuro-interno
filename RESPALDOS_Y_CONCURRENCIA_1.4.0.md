# Versión 1.4.0 — política local definitiva

## Instalación y datos

Instalación global en `C:\Program Files\FuturoConstrucciones`, con el mismo AppID y GUID determinista. Datos en `C:\ProgramData\FuturoConstrucciones`. Las cookies y cachés siguen separadas por cuenta de Windows. No se abren puertos ni se usan servicios externos.

Cerrar todas las instancias antes de instalar. El instalador utiliza el nuevo motor para crear la copia previa antes de modificar los datos de ProgramData. La primera migración desde AppData conserva el origen y genera copias consistentes; posteriormente solo se trabaja en ProgramData. Si la versión anterior no está registrada, la copia se etiqueta `sin-version` en lugar de inventar un número.

## Concurrencia bloqueante

Cada formulario contiene la revisión firmada de los datos con que se dibujó. Los disparadores de SQLite incrementan una revisión común con cada cambio de las tablas de negocio. El servidor compara y ejecuta el guardado dentro de una misma transacción IMMEDIATE, con un candado entre procesos y timeout SQLite de 30 segundos.

Si la revisión no coincide, responde 409 sin ejecutar la operación. Electron recarga la pantalla. No reintenta automáticamente el POST. El sondeo de cambios externos corre cada segundo y fuerza la recarga incluso si hay campos sin guardar: esas ediciones se descartan, según la preferencia confirmada. Un guardado AJAX propio actualiza únicamente las revisiones de sus formularios coincidentes para evitar un conflicto consigo mismo.

## Triple capa

1. **Preactualización:** snapshot completo de SQLite, adjuntos y configuración, con manifiesto y hashes, en `backups\pre-upgrade\<version-anterior>--<fecha>`. Se conserva sin la retención diaria; crear la misma actualización otra vez no duplica una copia ya verificada.
2. **Diarios y semanales:** al arrancar, snapshots completos en `backups\daily\AAAA-MM-DD` y `backups\weekly\AAAA-Wnn`. Se conservan los siete días y cuatro semanas más recientes que tengan copia; no se fabrican respaldos de períodos en los que no se inició la app. Las instancias simultáneas coordinan esta tarea por candados.
3. **Último guardado:** tras confirmar la transacción, una cola en segundo plano actualiza `backups\futuro_construcciones_last_save.db` mediante la API oficial de SQLite. Las solicitudes se agrupan y el motor espera a que la cola termine al cerrar normalmente. Es una copia de SQLite, no de adjuntos/configuración. La publicación es atómica: un fallo conserva la copia válida anterior.

La capa asíncrona puede estar todavía en curso si se corta la energía inmediatamente después de confirmar un guardado. La base principal usa WAL y sincronización FULL; los respaldos no convierten un corte físico en una garantía de copia instantánea.

## Purga autorizada

Una vez verificadas las nuevas copias diaria, semanal y de último guardado, se eliminan las estructuras heredadas dentro de `ProgramData\FuturoConstrucciones\backups`. Esto incluye archivos de copia manual antiguos, carpetas `antes-*` y snapshots temporales de la migración inicial. La purga es idempotente y conserva las categorías `pre-upgrade`, `daily`, `weekly`, `recovery` y el archivo de último guardado con su metadata.

No se eliminan registros de la base principal, los originales de AppData ni carpetas externas como `F:\backups`. No se siguen enlaces o puntos de unión. Si no se puede crear una nueva copia válida, no se inicia la purga. Los archivos principales `media`, `config` y la base quedan fuera de su alcance.

## Restauración de Emergencia

Administración → Restauración de Emergencia muestra las copias disponibles y un único botón Restaurar. Cerrar primero la app en la otra cuenta. La instancia actual detiene su motor, verifica el respaldo y solicita el candado exclusivo. Si otra instancia sigue abierta, la restauración se rechaza sin sustituir datos.

Se crea una copia previa completa dentro de `backups\recovery`. Las copias completas recuperan base, adjuntos y configuración; Último guardado recupera solo SQLite. Al terminar se borran las cookies de la instancia y se vuelve a la pantalla de ingreso. Ante una restauración interrumpida se bloquea el arranque hasta recuperar la copia indicada en `.restore-in-progress.json`.

Las herramientas de mantenimiento por consola siguen disponibles según `INSTALACION_COMPARTIDA.md`. Antes de volver a una versión anterior, conservar un snapshot completo y recuperar su base compatible; no apuntar una versión antigua a la base actual.

## Alcance de las pruebas

Los ensayos se realizan exclusivamente en carpetas y bases temporales: retención de 40 días, purga acotada, rechazo de base corrupta, instantáneas etiquetadas con versión anterior, último guardado tras commit, rollback y dos motores que compiten con el mismo estado. Solo uno puede confirmar; el otro debe recibir 409. No se ejecuta la purga sobre datos operativos durante el desarrollo.
