# Burbujas, múltiples destinos y búsqueda por remito — 05/11/2026

Implementado sobre `F:\Futuro interno - Claudio Mejorado\Futuro interno` (v1.2.0). La copia de `C:\Codex\Futuro interno` corresponde a una versión anterior y no se modificó.

## Estrategia de datos

1. Los remitos siguen en `MovementRemittance`; el formulario transmite una lista JSON y valida cada código y el máximo de diez.
2. Choferes y destinos se guardan en los campos existentes, separados por líneas; 0046 amplía esos campos a texto sin reescribir registros anteriores.
3. Las lecturas y exportaciones conservan los campos y relaciones originales, incluyendo remitos históricos irregulares al editar sin modificarlos.
4. No se añaden relaciones a los reportes: `period_report` mantiene la precarga y se verificó que no supera tres consultas.

## Comportamiento implementado

- Burbujas removibles, Enter sin enviar el formulario, botón +, sugerencias de choferes y obras, y confirmación del texto pendiente al guardar. El componente se inicializa también en navegación parcial.
- Los nuevos remitos no admiten espacios ni comas; teclado, pegado y escritura se controlan en el navegador. El servidor valida también longitud máxima de 80 caracteres y hasta diez remitos. Sin JavaScript se pueden enviar códigos separados por líneas.
- Una salida con varias obras configuradas registra un único `Movement.is_toll`. La carga se pide una vez; quitar todas las obras con peaje limpia la carga. Cambiar solamente entre obras con peaje del mismo vehículo conserva la carga.
- La edición completa normaliza las listas y recalcula el peaje si cambia vehículo o destino. La edición de peajes mantiene su alcance original y permite editar remitos con burbujas; exige carga cuando corresponde a un peaje.
- Los remitos históricos con espacios, comas o saltos de línea se pueden conservar literalmente. No se crean nuevos códigos irregulares. Una lista histórica de más de diez puede conservarse sin cambios; las nuevas salidas mantienen el límite estricto.
- Historial completo: búsqueda parcial o exacta por remito, sin duplicar un movimiento que tenga varios remitos coincidentes. Los filtros de chofer/obra encuentran también integrantes de listas múltiples.
- La ruta `historial-completo/exportar/` usa el mismo código de filtrado que la pantalla y exporta todos los resultados filtrados a Excel, PDF, Word e impresión. Buscar no descarga un archivo accidentalmente por el selector de formato.
- Las plantillas muestran los nombres/destinos múltiples en líneas separadas. Los reportes conservan una fila por salida; no multiplican kilometraje ni peajes.
- Se conservaron los tokens de operación y el middleware de idempotencia. No se modificó el protocolo de Electron, la configuración del servidor ni los permisos de los formularios.

## Verificación

- **296 pruebas Django aprobadas**, incluyendo siete nuevas pruebas de backend.
- **11 pruebas JavaScript aprobadas**: chips, teclado/pegado, límite, eliminación, texto pendiente, contenido tratado como texto, kilometraje con obra oculta, peaje único y redirecciones de escritorio.
- Migración temporal **0045 → 0046 → 0045**: mismos registros y remitos en ambas direcciones.
- `makemigrations --check --dry-run`: sin cambios pendientes de generar.
- Se generaron respuestas reales de los cuatro formatos de exportación con datos ficticios; se comprobó también la consulta compartida y ausencia de duplicados en las filas exportadas.
- Evidencias y pruebas reproducibles en `auditoria/chips-2026-11-05/`. Las pruebas no utilizan la base operativa.

## Código entregado

`auditoria/chips-2026-11-05/codigo-implementado.md` contiene completas las funciones y clases principales modificadas, las plantillas del flujo, el componente JavaScript, CSS y los nuevos tests. Los archivos activos del proyecto contienen la implementación.

No fue necesario modificar `reports.py`, `pdf_exports.py` ni `_export_controls.html`: la integración conserva su contrato y reutiliza sus controles y generadores.

## Activación y límites

No se aplicó 0046 a datos reales ni se inició un servidor con la base operativa. Antes de actualizar, cerrar todas las sesiones y obtener un respaldo consistente. El motor de escritorio aplica migraciones al arrancar, por lo que también requiere respaldo previo.

**Instalador actualizado generado: `desktop/release/Futuro-Construcciones-Setup-1.2.1.exe`.** Incluye el motor recompilado y los cambios de esta etapa; el archivo anterior 1.2.0 se conservó. El motor empaquetado arrancó correctamente, aplicó 0046 sobre una base temporal y coincidió con la huella de las fuentes. Se verificaron los estáticos del paquete. No se instaló sobre datos reales. La firma Authenticode figura como NotSigned. Hash y tamaño: `auditoria/chips-2026-11-05/instalador-verificado.json`.

La prueba de retroceso demuestra preservación de datos en SQLite, pero una aplicación antigua no ofrece la edición de listas múltiples: para volver a esa aplicación después de usar las nuevas funciones conviene restaurar la copia previa y conservar por separado los datos nuevos.

No se hizo una revisión visual completa en navegadores/móviles ni una instalación interactiva del ejecutable. Se probó directamente el motor incluido en el paquete recompilado. Las pruebas JavaScript ejercitan los eventos con un entorno DOM simulado; no sustituyen esa aceptación visual.
