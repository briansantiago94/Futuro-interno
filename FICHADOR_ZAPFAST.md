# Fichador → ZapFast: revisión de compatibilidad

Estado: preparación; no hay envío de WhatsApp habilitado ni instalador nuevo para esta función.

## Archivo real del usuario

- `AEWD212260233_attlog.dat`: 93293 bytes, 2104 filas únicas, ASCII sin BOM, CRLF.
- Seis columnas separadas por TAB. ID alineado a derecha en 14 caracteres; fecha/hora local con segundos.
- Las cuatro columnas adicionales observadas contienen respectivamente: `1`; `0/1`; `1/3/15`; `0`.
- El codec `fichador_pc/attlog.py` conserva todas las columnas y el orden sin deducir sus valores.
  Cinco pruebas pasaron y el archivo real se decodificó y reconstruyó idéntico byte por byte.
- `log.txt` contiene 26 avisos `/mnt/removable/md5 not found`, no registros de asistencia.
  No corresponde inventar un log USB nuevo en una lectura LAN.

El agente actual conserva en su cola solo ID/hora. La exportación completa necesitará otra lectura LAN
y conservar metadatos de las fichadas; no reconstruir esas columnas desde la web ni asignar ceros
sin comprobación. pyzk 0.9 devuelve `status` y `punch`; en algunos formatos decodifica `workcode` pero
no lo conserva en Attendance. Debe verificarse el formato del MB360 real antes de afirmar equivalencia
de una exportación LAN con la USB. El codec probado por sí solo no prueba la conexión física.

## ZapFast

Fuente revisada: https://github.com/crmne/zapfast, `src/single_instance.rs`, `src/app.rs`, `src/backend.rs`.
Su control externo ofrece show/ping/quit/reload-themes/open/invite. `open` puede abrir el chat y
prellenar texto, pero no adjuntar/enviar documentos. El envío interno sí usa `Command::SendFiles`.
No hay que inventar un argumento CLI que no existe ni confundir recepción de un comando con envío
confirmado por WhatsApp.

Decisión solicitada al usuario: edición adaptada con puente local y confirmación (recomendada), o
conservar ZapFast original y evaluar control de interfaz. No modificar ni reemplazar su aplicación
hasta resolver esta preferencia. Nunca copiar claves de sesión entre perfiles de Windows.

## Comportamiento ya aprobado

- Todo el historial en cada archivo, incluidos fines de semana; nunca solo las novedades.
- Un chat y hora configurables. Envíos solo lunes-viernes en hora argentina, sin duplicar al cambiar usuario.
- Abrir ZapFast si está cerrado; si falta vincular WhatsApp, alerta central y pantalla QR nativa.
- Mantener pendientes hasta poder autenticar y confirmar el envío. No enviar reintentos en fin de semana.
- Mantener el envío a la web existente y sus pendientes independientes del estado de WhatsApp.
- Ejecutar interfaz/WhatsApp en la sesión interactiva, no en el proceso SYSTEM del sincronizador.

Antes de distribuir: comprobar metadatos LAN contra la muestra, envío/confirmación en la edición de
ZapFast elegida, destinatario estable por identificador y no solo nombre, horario/fin de semana,
sesión sin vincular, pérdida de red y cambio Garita/Santiago. No enviar archivos a ningún chat durante
la preparación: todavía no se seleccionó el destinatario.
