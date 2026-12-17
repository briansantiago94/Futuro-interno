# Integración MB360

`fichador_pc/` es el cliente Windows. Consultas 10 s, envíos 300 s; solo pendientes, primera carga completa.
Su instalador configura una tarea SYSTEM y un indicador para todas las sesiones de Windows. No ejecutarlo
en una PC que no deba consultar el reloj. El ZIP entregable incluye ejecutable y fuentes, sin credenciales.

## Receptor

POST HTTPS `/api/fichador/fichadas`, `Authorization: Bearer <clave>`, `Content-Type: application/json`.
JSON: `{"fichadas":[{"id":"123","fecha_hora":"2026-11-13T07:30:00","estado":0}]}`.
`estado` es opcional: es el botón apretado en el reloj (0 entrada, 1 salida, 2 salida a descanso,
3 regreso, 4 entrada horas extra, 5 salida horas extra). Si viene, debe ser un entero 0–255; los códigos
desconocidos se guardan como "sin dato". Los agentes anteriores no lo mandan y siguen funcionando.
Publicar primero la web (y la migración flota0055) y recién después instalar un agente que mande `estado`:
la web anterior rechaza lotes con claves que no conoce.
Admite 1–500 filas y como máximo 100000 bytes. Fechas sin zona, interpretadas explícitamente en Buenos Aires.
La confirmación mantiene `parsed`, `imported`, `duplicates`, `skipped`, `unknown_people`.
El encabezado `X-Fichador-Check: 1` activa una comprobación sin escrituras: devuelve `parsed`,
`existing` y `missing` (índices del lote). Exige exactamente la misma autenticación, HTTPS y validación.
El modo manual del agente comprueba pendientes en grupos de hasta 500 y solo envía faltantes;
conserva la unicidad transaccional aunque una carga concurrente se adelante entre consulta y envío.
El botón usa un evento Windows Global compartido con SYSTEM. Usuarios comunes solo pueden señalarlo;
no pueden leer la clave ni modificar el ejecutable. Una solicitud manual persiste en la SQLite privada
y se reanuda tras errores o reinicios. No hay límite de 40 segundos para el trabajo manual completo;
cada petición mantiene timeout y tamaño limitado. Se mantiene el límite automático de 40 segundos/ciclo.
El cliente utiliza lotes de 50 para limitar el trabajo dentro de una función Vercel de 60 segundos.

Autenticación independiente de usuarios; solo esta vista queda exenta de CSRF y de sesión en CloudGuard.
Deshabilitada sin `FICHADOR_TOKEN` fuerte ni un digest aprovisionado. `FICHADOR_TOKEN`, si está definido,
tiene precedencia. Alternativamente, `configurar_fichador --key-file <archivo-privado-nuevo>` genera una
clave y guarda solo SHA256 en FichadorSync, evitando secretos en Git y cambios de variables de Vercel.
Ejecutar el comando en entorno administrativo contra la base correcta, nunca desde una petición pública.
No muestra la clave en consola. Distribuirla por separado al administrador de la PC destino.
Para revocar sin variable de entorno: vaciar `FichadorSync.token_digest` desde administración del servidor.

Primero aplicar migración flota0048, luego publicar código y configurar clave. Es compatible con la versión
anterior de la aplicación; no cambia ni elimina datos de negocio. La tabla nueva recibe la protección RLS
del trigger ya instalado. Si se revierte el código, conservar la tabla y la cola; retirar el token para revocar.

Cada lote se valida completamente antes de escribir y se confirma en una transacción. El registro único
FichadorSync serializa agentes concurrentes; los advisory locks por ID también coordinan con las cargas
manuales y la reconstrucción de jornadas en PostgreSQL. Se conserva la unicidad `(dni,punched_at)`.
Reintentos con todo duplicado no generan importaciones ni reconstruyen jornadas. Los lotes nuevos
acumulan una importación por día de recepción, sin adjuntos; no se crea una fila por cada consulta.
Estado: una sola fila actualizada. Los errores de transporte se muestran localmente, no se inventan en web.
La web muestra última recepción, no presencia en línea: sin novedades no hay heartbeat a Vercel.
Los IDs desconocidos quedan guardados para asociarlos posteriormente como en las cargas manuales.

Restaurar datos de negocio no reemplaza la autorización del agente: importaciones SQLite/JSON excluyen
FichadorSync. Las exportaciones SQLite completas pueden contener el digest igual que hashes de usuarios;
las exportaciones JSON de negocio lo excluyen. Guardar todos los respaldos como archivos privados.

## Entrada o salida

La web no decide el tipo solo por el botón ni solo por la hora (`flota/punch_classifier.py`). Para cada ID
evalúa la secuencia completa de fichadas y elige la interpretación con menos penalizaciones: alternancia
entrada/salida, horario de la jornada asignada, duración del turno y, si llegó, el botón del reloj. Así un
error suelto (botón mal apretado, salida olvidada, un día de 15 h) queda en ese día y no invierte los siguientes.

- Botón contradicho por el orden y el horario: se corrige y queda la nota "Se apretó Entrada; se tomó como Salida".
- Dos fichadas en menos de 15 minutos: la segunda es "Repetida" y no cuenta.
- Interpretación que gana por poco margen: la fichada y su día quedan "para revisar".
- Si todas las fichadas con botón de una persona dicen lo mismo, el reloj no distingue botones y se ignora.
- Corrección manual (ficha de la persona → Fichadas originales → Corregir): manda sobre todo y se conserva al
  recalcular. "Automático" la quita. Requiere permiso de gestión de asistencia.

Subir el DAT del reloj (`/asistencia/importar/`) completa el botón de fichadas que ya estaban cargadas sin él.
Tras cambiar las reglas, `manage_cloud.py reclasificar_fichadas` recalcula todo el historial; si no, cada ID se
recalcula con su próxima fichada. No borra fichadas ni correcciones manuales.

## Validación

`python manage.py test flota.test_fichador --settings=cloud.test_settings`

`python manage.py test flota.test_clasificacion_fichadas`

`python -m unittest discover -s fichador_pc -p 'test_*.py'`

CI PostgreSQL ejecuta además la carrera de dos reintentos simultáneos; SQLite omite ese caso porque
no reproduce bloqueos de fila de PostgreSQL. No ejecutar tests automatizados sobre la base de producción.
Validación real: instalar en PC destino, esperar carga inicial, fichar una vez, esperar próximo envío y
comprobar que una segunda lectura no aumenta el total. No borrar registros reales como limpieza de prueba.
