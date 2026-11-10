# Versión 1.4.1

Se incorporó la navegación y carga rápida aprobadas en la prueba aislada.
Iconos con etiquetas, sección activa resaltada, observaciones plegadas,
múltiples destinos/choferes/remitos y avisos verdes de dos segundos.
Se conservan las reglas de kilometraje y el carácter opcional de los remitos.

La aplicación Electron consulta datos actuales al ingresar y navegar.
No sondea para forzar recargas ni rechaza formularios por cambios de otra sesión.
Este comportamiento presupone turnos sin solapamiento; SQLite conserva WAL,
transacciones y los bloqueos de escritura. Se mantienen respaldos triples,
restauración de emergencia y separación ProgramFiles/ProgramData/perfiles.
La descripción del refresco bloqueante en la documentación 1.4.0 es histórica.

No se trasladaron bases, usuarios, contraseñas ni accesos de la demostración.
El instalador 1.4.0 existente no incorpora estos cambios: requiere recompilar.

## Ajustes de KM y teclado
El KM de entrada permite posicionar el cursor: al enfocar desde teclado queda
al final del inicio sugerido; un clic conserva la posición elegida. No se
reformatea durante la escritura. La validación de enteros no negativos sigue
en el servidor.
F2/Ctrl+N abre el alta disponible de la pantalla, sin actuar en editores,
formularios pendientes ni modales. Ctrl+F enfoca la búsqueda de la lista.
Esc cierra primero el modal/selector o limpia únicamente el texto de búsqueda,
conservando fechas y los demás filtros. Sin búsqueda/alta visible, el atajo
queda sin interceptar. No se modificó almacenamiento ni respaldos.

## Sugerencias del historial
Choferes, destinos, vehículos externos y proveedores se ordenan por cantidad
 de usos y, en caso de empate, por fecha del último uso. Los nombres sin uso
 del catálogo quedan después. Cada destino/chofer de una salida múltiple se
 cuenta por separado. Se unifican variantes de mayúsculas y espacios.
Las sugerencias de texto aparecen desde dos caracteres. Flechas marcan una
opción; Enter o Tab aceptan la marcada, Esc cierra. Sin marcar una opción,
el texto escrito se conserva para permitir valores nuevos sin forzarlos.
El selector de vehículos de la flota conserva su apertura y validación.
No hay migraciones ni cambios de almacenamiento, respaldos, filtros o KM.

## Exportaciones
Botón con icono y color según Excel/PDF/Word, foco accesible y estado Generando.
La descarga reutiliza los filtros de su formulario. Se bloquean clics repetidos
hasta recibir el archivo; el botón se recupera también ante un error.
Nombres Reporte_[módulo]_[filtros]_[período], seguros para Windows, usando
el período validado por el reporte. Los datos exportados no se modificaron.
