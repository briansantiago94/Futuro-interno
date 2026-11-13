# Fichador → ZapFast: revisión de compatibilidad

Estado: implementación en rama codex/fichador-zapfast, PR #11 en borrador. Compilación Windows
nativa correcta (Actions 43457992029), cliente empaquetado y 39 pruebas verificadas. Paquete para
prueba en la PC del reloj; todavía no se eligió un destinatario real ni se enviaron mensajes.

## Archivo real del usuario

- `AEWD212260233_attlog.dat`: 93293 bytes, 2104 filas únicas, ASCII sin BOM, CRLF.
- Seis columnas separadas por TAB. ID alineado a derecha en 14 caracteres; fecha/hora local con segundos.
- Las cuatro columnas adicionales observadas contienen respectivamente: `1`; `0/1`; `1/3/15`; `0`.
- El codec `fichador_pc/attlog.py` conserva todas las columnas y el orden sin deducir sus valores.
  Cinco pruebas pasaron y el archivo real se decodificó y reconstruyó idéntico byte por byte.
- `log.txt` contiene 26 avisos `/mnt/removable/md5 not found`, no registros de asistencia.
  No corresponde inventar un log USB nuevo en una lectura LAN.

clock_export.py lee por LAN el buffer completo y conserva punch/verificación/workcode en formatos
de 16 bytes. Para 40 bytes solo acepta la zona adicional cero, como en la muestra; rechaza otros
valores sin adivinar su significado. Una exportación fallida no detiene la sincronización web.
Debe verificarse el formato del MB360 real antes de afirmar equivalencia física con su USB.

## ZapFast

Fuente revisada: https://github.com/crmne/zapfast, `src/single_instance.rs`, `src/app.rs`, `src/backend.rs`.
Su control externo ofrece show/ping/quit/reload-themes/open/invite. `open` puede abrir el chat y
prellenar texto, pero no adjuntar/enviar documentos. El envío interno sí usa `Command::SendFiles`.
No hay que inventar un argumento CLI que no existe ni confundir recepción de un comando con envío
confirmado por WhatsApp.

El usuario eligió explícitamente una edición adaptada con puente local. Esta edición privada modifica
el límite de producto de ZapFast original que excluye automatización; no es un cambio upstream ni una
edición oficial. La fuente está fijada a 4497f08cee368235dedb4848990916bb40bfc88e. El puente solo se
activa con FUTURO_FICHADOR_BRIDGE=1, usa carpetas privadas por usuario y no abre un servidor de red.
Se reutilizan preparación, cifrado, envío y confirmación nativos. No copiar claves de sesión entre perfiles.

## Comportamiento ya aprobado

- Todo el historial en cada archivo, incluidos fines de semana; nunca solo las novedades.
- Un chat y hora configurables. Envíos solo lunes-viernes en hora argentina, sin duplicar al cambiar usuario.
- Abrir ZapFast si está cerrado; si falta vincular WhatsApp, alerta central y pantalla QR nativa.
- Mantener pendientes hasta poder autenticar y confirmar el envío. No enviar reintentos en fin de semana.
- Mantener el envío a la web existente y sus pendientes independientes del estado de WhatsApp.
- Ejecutar interfaz/WhatsApp en la sesión interactiva, no en el proceso SYSTEM del sincronizador.

## Separación de Vercel

WhatsApp funciona con reloj LAN + PC + ZapFast + internet. No consulta ni necesita Vercel, la base de
la web ni la clave web. La lectura LAN produce el DAT independientemente de la cola de importaciones
web. En instalación nueva se puede omitir la clave web. En actualización se conserva la configuración
previa; no se desactiva una integración que el usuario ya usaba.

El planificador usa Argentina y una clave diaria compartida entre usuarios. Reintenta fallos anteriores
al envío; un resultado incierto no reenvía a ciegas. La edición nativa confirma con el ID de mensaje de
WhatsApp y rechaza pedidos vencidos o iniciados en fin de semana. Los pendientes necesitan un DAT
completo leído en los últimos 45 segundos, nunca un archivo viejo presentado como actual.

En la prueba física: comprobar metadatos LAN contra la muestra, envío/confirmación en la edición de
ZapFast elegida, destinatario estable por identificador y no solo nombre, horario/fin de semana,
sesión sin vincular, pérdida de red y cambio Garita/Santiago. No enviar archivos a ningún chat durante
la preparación: todavía no se seleccionó el destinatario.
