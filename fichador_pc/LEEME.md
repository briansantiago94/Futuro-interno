# Futuro Fichador — Windows 11 x64

Instalar una sola vez en la PC conectada al reloj y a internet, desde Santiago.
No instalar en la PC de desarrollo si no es la que consulta el reloj.

1. Descomprimir todo el ZIP. No ejecutar desde dentro del ZIP.
2. Abrir `Instalar.cmd` y aceptar la elevación de administrador.
3. Si ya usabas la integración web, conserva su clave automáticamente. En instalación nueva,
   la clave web es opcional: Enter permite usar solo WhatsApp. No es la contraseña de Santiago.
4. Clic derecho en el indicador > Configurar WhatsApp. Seguir los pasos del apartado siguiente.
5. Cerrar y abrir sesión en Garita para que aparezca también su indicador junto al reloj de Windows.
   Puede estar dentro de los iconos ocultos de la barra de tareas: arrastrarlo a la zona visible.

No requiere Python ni instalar ZapFast por separado: incluye ZapFast Futuro, una edición privada adaptada.
La lectura del reloj funciona para toda la PC. WhatsApp requiere una sesión Windows abierta y vinculada.
Garita no necesita administrador. Una vez instalada, se puede borrar la carpeta extraída del ZIP.

## Configurar WhatsApp

1. Clic derecho en el indicador > Configurar WhatsApp > Abrir / vincular ZapFast Futuro.
2. Vincular WhatsApp escaneando el QR nativo desde el teléfono si lo pide.
3. Actualizar la lista, elegir la cuenta y el único chat destinatario, y fijar la hora argentina.
4. Antes de activar, usar Abrir DAT local (sin enviar) y probar ese archivo en el programa ZKTeco.
   Compararlo con una descarga USB del mismo historial, sin fichadas nuevas entre ambas lecturas.
   Todavía no está demostrada la igualdad física LAN/USB; no activar hasta validar esa prueba.
5. Una vez validado, marcar Activar envío diario y guardar. Si hoy ya pasó la hora y es día hábil,
   enviará al activar.

Envía un archivo DAT con TODO el historial disponible en el reloj, incluidos sábados y domingos.
Solo envía de lunes a viernes, una vez por día entre ambos usuarios. No depende de Vercel.
No genera el log de avisos USB: ese archivo no contiene fichadas.

Si ZapFast está cerrado lo abre. Si WhatsApp necesita vincularse, muestra una alerta y abre su QR;
el envío queda pendiente. Cada usuario Windows que vaya a usarlo debe vincular su propio perfil.
Se puede vincular el mismo teléfono; la cuenta configurada debe estar disponible en el usuario activo.
No copiar carpetas ni claves de sesión entre Santiago y Garita. No suspender la PC.

Un envío solo figura confirmado después de la confirmación de WhatsApp. Si queda incierto,
revisar el chat: no se reenvía a ciegas para evitar duplicados. No garantiza lectura por el destinatario.
La exportación LAN debe ser completa y reciente; si el reloj falla, espera y muestra el problema.
El formato LAN del MB360 todavía requiere comparación física con su archivo USB en la PC destino.

## Hora del reloj

El agente comprueba la hora del MB360 al iniciar y cada 5 minutos (igual que el envío a la web). Primero verifica la hora de Windows con
NTP (time.windows.com, Cloudflare o Google; error máximo 2 minutos) y que la zona sea UTC-3. Ajusta el
reloj solo si difiere más de 30 segundos, y confirma el ajuste leyéndolo de nuevo. Si algo falla no toca
el reloj, lo muestra en el indicador ("Revisar hora del reloj") y reintenta a los 5 minutos.
No lee ni borra usuarios o fichadas. Para desactivarlo: `"ajustar_hora": false` en `privado\config.json`.

Reemplaza al programa separado «Futuro Reloj Fichador» (FuturoHoraFichador): el instalador lo borra
de todas las cuentas (acceso de inicio, testigo, programa y su carpeta) para que no queden dos ajustando.

## Archivo de WhatsApp (solo Santiago)

Si la PC tiene las cuentas de Windows Santiago y Garita (y ambas iniciaron sesión alguna vez),
el instalador activa el archivo de WhatsApp. ZapFast Futuro queda abierto oculto en las dos cuentas
y guarda una copia cifrada de lo que recibe: textos, adjuntos y también los mensajes borrados
(eliminados para todos o desde el teléfono). El agente del fichador junta esas copias en
`ProgramData\FuturoArchivo\privado`, que solo Santiago y Windows pueden leer.

Para consultarlo: clic derecho en el indicador > **Archivo de WhatsApp** (la opción solo aparece en
Santiago). Permite buscar, ver solo eliminados y exportar adjuntos completos. No envía mensajes.

No recupera mensajes borrados antes de la instalación ni lo que llegue con la PC apagada, sin internet
o con WhatsApp desvinculado. No cerrar sesión de Windows. El archivo no se puede descifrar copiándolo
a otra PC (usa la protección de esta instalación de Windows). No borrar `ProgramData\FuturoArchivo`.
Si estaba instalado el «Archivo local - Santiago» por separado, el instalador lo reemplaza y conserva
los datos ya capturados.

## Enviar ahora a la web

Clic derecho en el indicador junto al reloj de Windows > **Enviar fichadas a la web**.
Disponible para Santiago y Garita, sin elevar permisos. Comprueba primero qué pendientes ya existen
en la web y solo transmite las faltantes, en lotes de hasta 500. Continúa hasta vaciar la cola;
durante el envío muestra progreso por recuento de pendientes y desactiva el botón para evitar dobles clics.
Si falla internet, conserva la solicitud y las pendientes; reintenta a los cinco minutos o al pulsar
nuevamente. Si el agente se reinicia, reanuda el envío manual. No reenvía fichadas ya confirmadas.
El modo automático recibe cada fichada al instante y la envía en uno o dos segundos.

Para actualizar una instalación existente, ejecutar el nuevo `Instalar.cmd` desde Santiago y aceptar
administrador. Conserva cola, clave y configuración; no desinstalar ni borrar carpetas. Reinicia el
agente y los indicadores de esta instalación. Si Garita no ve el menú nuevo, cerrar y abrir su sesión.

Si falla el instalador, la ventana queda abierta hasta presionar Enter y muestra la etapa y el error.
También guarda `%TEMP%\Futuro-Fichador-instalacion-error.txt`. El archivo contiene información del fallo,
sin la clave de integración. La actualización pausa el arranque automático, espera el cierre del agente
y reintenta reemplazar archivos bloqueados; al terminar o fallar vuelve a habilitar las tareas anteriores.

## Funcionamiento

- Tiempo real: entre lecturas, el reloj avisa cada fichada en el momento (avisos en vivo, por la misma
  conexión). Cada 30 segundos hace además una lectura completa: mantiene al día el DAT de WhatsApp y
  recupera cualquier aviso que se haya perdido.
- Si el reloj no acepta avisos en vivo, vuelve a leerlo cada 10 segundos y lo reintenta a los 10 minutos.
  Para desactivarlos: `"avisos_en_vivo": false` en `privado\config.json`.
- Primera lectura: conserva todo el historial en la cola local.
- Compara ID de persona + fecha/hora con su SQLite y solo agrega novedades.
- Guarda y envía también el botón apretado (Entrada/Salida). La web lo usa como una pista más: si contradice
  el orden y el horario de la persona, lo corrige. Una cola de una versión anterior se actualiza sola al iniciar.
- Las fichadas nuevas salen a la web en uno o dos segundos (avisos en tiempo real en el teléfono). En la hora
  pico, las que llegan dentro de los mismos 2 segundos viajan juntas, en lotes de hasta 50 registros.
  Si falla internet, reintenta cada minuto; sin pendientes no envía fichadas.
- Cada 5 minutos envía una señal de vida (si lee el reloj y cuántas fichadas quedan pendientes). Si la web deja de
  recibirla durante 15 minutos, avisa en los teléfonos con "Problemas del fichador" activado.
- El envío automático dispone de 40 segundos de trabajo por ciclo para evitar saturar la web al recuperar el historial.
  Si el historial es grande, su carga inicial continuará en ciclos posteriores.
- Solo marca enviado un lote completamente confirmado. Los reintentos son idempotentes en la web.
- Puede enviar la cola pendiente aunque falle una lectura posterior del reloj.
- No borra registros del reloj. Consulta hora local del reloj: revisar que sea la hora argentina.
- Las lecturas y los envíos usan hilos separados para que HTTPS no detenga la consulta del reloj.

## Indicador y recuperación

Doble clic en el indicador abre estado, pendientes, última lectura y último envío confirmado (horarios UTC).
Información = funcionamiento normal; advertencia = pendientes; error = revisar reloj, internet o proceso.
El menú permite abrir Asistencia. No se muestran IDs, fichadas ni claves en el indicador.

Windows configura dos tareas SYSTEM: un agente sin límite de duración y un supervisor al arrancar y
cada minuto. Inicia el agente si falta y lo
reinicia si deja de responder durante más de 3 minutos. El indicador también se vuelve a abrir si falla.
La recuperación es automática pero requiere que Windows y el Programador de tareas estén funcionando.
No desactivar el Programador de tareas ni suspender la PC que debe leer el reloj.

## Configuración y reparación

Instalación: `C:\ProgramData\FuturoFichador`. Programas de solo lectura para usuarios normales.
`privado\config.json`: IP `192.168.0.201`, puerto `4370`, clave del reloj `0` y dominio HTTPS habitual.
Solo administrador puede modificar configuración, cola y clave. Ajustar la IP si la red de esa PC lo requiere.
La clave está protegida con DPAPI de esa máquina y permisos de SYSTEM/Administradores.
La cola y los logs rotativos son privados; no instalar en OneDrive ni mover la cola a carpetas compartidas.

Para reparar: ejecutar nuevamente `Instalar.cmd` como Santiago. Conserva configuración y cola.
Para cambiar la clave, el administrador debe retirar `privado\clave.bin` y reinstalar introduciendo la nueva.
La cola no debe borrarse: es lo que evita reenviar el historial en cada inicio.
Si se pierde, el servidor igualmente evita duplicar fichadas, pero deberá revisarse todo el historial otra vez.

Para desactivar: como administrador, deshabilitar las tareas `Futuro Fichador - Supervisor` y
`Futuro Fichador - Agente`, detener el
ejecutable de esta instalación y retirar el acceso `Futuro Fichador` de Inicio común. Conservar `privado`
si se prevé reactivar; contiene el historial de confirmaciones. Rotar/deshabilitar la clave en la web.

## Alcance de la prueba

Se probaron cola, tiempos, confirmaciones, reintentos y receptor con pruebas automatizadas.
La conexión al MB360, el arranque al reiniciar y el cambio Garita/Santiago deben comprobarse en la PC destino.
Para WhatsApp se verificaron horario argentino, fines de semana, historial completo, confirmaciones,
fallos y exclusión de duplicados entre usuarios con datos ficticios. El primer envío real y la
equivalencia LAN/USB se deben comprobar en la PC del reloj después de elegir el destinatario.
No se enviaron mensajes durante la preparación.

## Código y dependencias

Se incluye el código fuente completo del agente y scripts en `fuentes/` y las licencias en `licencias/`.
El agente incluye pyzk 0.9 (GPL-2.0) y future. La distribución del agente se ofrece bajo GPL-2.0.
El ejecutable Windows x64 se genera con Python 3.12 y PyInstaller 6.22.0, sin consola.
