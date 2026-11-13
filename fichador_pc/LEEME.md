# Futuro Fichador — Windows 11 x64

Instalar una sola vez en la PC conectada al reloj y a internet, desde Santiago.
No instalar en la PC de desarrollo si no es la que consulta el reloj.

1. Descomprimir todo el ZIP. No ejecutar desde dentro del ZIP.
2. Abrir `Instalar.cmd` y aceptar la elevación de administrador.
3. Introducir la clave de integración entregada por separado. No es la contraseña de Santiago.
4. Esperar cinco minutos. En Asistencia aparecerá la última recepción y sus recuentos.
5. Cerrar y abrir sesión en Garita para que aparezca también su indicador junto al reloj de Windows.
   Puede estar dentro de los iconos ocultos de la barra de tareas: arrastrarlo a la zona visible.

No requiere Python. No necesita dejar abierta ninguna ventana. Solo hay un agente para toda la PC;
cambiar de usuario o cerrar sesión no interrumpe los envíos. Garita no necesita administrador.

## Enviar ahora

Clic derecho en el indicador junto al reloj de Windows > **Enviar fichadas**.
Disponible para Santiago y Garita, sin elevar permisos. Comprueba primero qué pendientes ya existen
en la web y solo transmite las faltantes, en lotes de hasta 500. Continúa hasta vaciar la cola;
durante el envío muestra progreso por recuento de pendientes y desactiva el botón para evitar dobles clics.
Si falla internet, conserva la solicitud y las pendientes; reintenta a los cinco minutos o al pulsar
nuevamente. Si el agente se reinicia, reanuda el envío manual. No reenvía fichadas ya confirmadas.
El modo automático sigue consultando cada 10 segundos y enviando cada cinco minutos.

Para actualizar una instalación existente, ejecutar el nuevo `Instalar.cmd` desde Santiago y aceptar
administrador. Conserva cola, clave y configuración; no desinstalar ni borrar carpetas. Reinicia el
agente y los indicadores de esta instalación. Si Garita no ve el menú nuevo, cerrar y abrir su sesión.

Si falla el instalador, la ventana queda abierta hasta presionar Enter y muestra la etapa y el error.
También guarda `%TEMP%\Futuro-Fichador-instalacion-error.txt`. El archivo contiene información del fallo,
sin la clave de integración. La actualización pausa el arranque automático, espera el cierre del agente
y reintenta reemplazar archivos bloqueados; al terminar o fallar vuelve a habilitar las tareas anteriores.

## Funcionamiento

- Consulta el reloj cada 10 segundos; el tiempo real también depende de la respuesta del dispositivo.
- Primera lectura: conserva todo el historial en la cola local.
- Compara ID de persona + fecha/hora con su SQLite y solo agrega novedades.
- Cada 5 minutos entrega pendientes, en lotes de hasta 50 registros; sin pendientes no llama a la web.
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
No se afirma conexión física ni recepción real hasta completar esa prueba.

## Código y dependencias

Se incluye el código fuente completo del agente y scripts en `fuentes/` y las licencias en `licencias/`.
El agente incluye pyzk 0.9 (GPL-2.0) y future. La distribución del agente se ofrece bajo GPL-2.0.
El ejecutable Windows x64 se genera con Python 3.12 y PyInstaller 6.22.0, sin consola.
