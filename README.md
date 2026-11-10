> **Versión web:** esta rama incluye el perfil Vercel con PostgreSQL y autorización administrativa Google. Ver [DESPLIEGUE_VERCEL.md](DESPLIEGUE_VERCEL.md). Las instrucciones de escritorio que siguen corresponden sólo a Electron.

# Futuro Construcciones 1.4.0 — escritorio local

Gestión de flota, recepción, personal y administración. Electron y Django se comunican mediante stdin/stdout y un protocolo interno. La aplicación no abre puertos ni necesita Internet.

Windows: una instalación global en `C:\Program Files\FuturoConstrucciones`; datos compartidos en `C:\ProgramData\FuturoConstrucciones`. Las cookies y la caché quedan separadas por cuenta de Windows. El alcance es dos cuentas en la misma PC, sin archivos SQLite sobre unidades de red.

Consultar [INSTALACION_COMPARTIDA.md](INSTALACION_COMPARTIDA.md) para instalar, migrar, probar, respaldar y revertir.

## Desarrollo

Con Python 3.12 y Node.js, desde la raíz:

```powershell
python tareas.py preparar
python tareas.py escritorio
python tareas.py pruebas
python tareas.py instalador
```

Dependencias locales verificadas: `requirements-lock.txt`; compilación: `requirements-build.txt`; Electron: `desktop/package-lock.json`. Desarrollo y pruebas deben utilizar FUTURO_DATA_DIR temporal, nunca datos operativos.

## Arquitectura

- `desktop/electron/main.js`: datos compartidos y sesión individual; protocolo interno, impresión y sondeo bloqueante cada segundo.
- `desktop/backend/desktop_wsgi.py`: motor local, migraciones con exclusión entre versiones y mantenimiento de datos.
- `flota/services/shared_storage.py`: descubrimiento de bases anteriores, validación, snapshots y restauración.
- `flota/services/process_lock.py`: candados nativos liberados por el sistema al terminar cada proceso.
- `desktop/build/shared-data.nsh`: preparación elevada y permisos únicamente en la carpeta de datos.
- `desktop/build/installSection.nsh`: sección de la plantilla de electron-builder 26.15.3 adaptadas para conservar instalaciones anteriores por usuario hasta validar la transición. Revisarlas al actualizar electron-builder.
- `desktop/seed`: semilla de instalaciones nuevas; nunca reemplaza bases existentes.

El nombre `app.local` es una identidad interna del motor, no un dominio publicado. Las migraciones y columnas históricas se conservan por compatibilidad y no habilitan integraciones externas.

Para transportar el proyecto pueden eliminarse `desktop/node_modules`, `desktop/backend/build` y `desktop/backend/runtime`. Conservar `desktop/build`: contiene los íconos y las instrucciones del instalador.

## Respaldos automáticos desde 1.4.0

La aplicación conserva siete copias diarias, cuatro semanales y una copia del último guardado confirmado. Antes de actualizar crea una copia completa etiquetada con la versión anterior. La administración muestra únicamente Restauración de Emergencia.

Los cambios de otra sesión fuerzan el refresco y descartan las ediciones pendientes. Cada envío lleva una revisión firmada; el servidor rechaza datos obsoletos dentro de la misma transacción de escritura. No se reenvían formularios automáticamente.

La purga automática solo actúa dentro de `backups` del directorio de datos, después de validar las nuevas copias. No borra registros de la base ni carpetas externas. Consultar `RESPALDOS_Y_CONCURRENCIA_1.4.0.md`.
