# Asistencia: presentación diaria
Tarjetas de total de personal activo, presentes con fichada, tardanzas según
la evaluación existente y personas sin fichada. Las tardanzas están incluidas
en presentes. Las ausencias son informativas y pendientes de verificar la
carga del archivo, sin modificar registros ni cálculo alguno.
El resumen general conserva la última asistencia de cada persona; las tarjetas
se identifican explícitamente con la fecha de hoy. Al elegir fecha cambian las
métricas a ese día. Accesos Ayer/Hoy y calendario, estados de colores, botón
Importar con icono y estado Procesando archivo. Se conserva el mensaje existente
con cantidad leída, nueva, duplicada e ignorada. Solo se procesa al enviar el
formulario; seleccionar un archivo no guarda ni importa automáticamente.
Fuente 1.4.2; el instalador 1.4.1 existente requiere recompilar para incluir esto.

Corrección de arranque al actualizar: las nuevas copias de SQLite se sellan
en modo DELETE. Los respaldos antiguos admiten auxiliares WAL vacíos sin
relajar la comprobación de contenidos ni ignorar WAL con transacciones.
