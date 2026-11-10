# Acumulado de tardanzas por persona
Histórico completo por defecto. Desde/Hasta inclusivos filtran la tabla y el
acumulado, que suma todos los días del período aunque la lista esté paginada.
Se cuenta la diferencia completa de entrada cuando excede la tolerancia de la
jornada existente, incluidas jornadas nocturnas y guardias de fin de semana.
No modifica fichadas ni asistencias. Las fichadas originales conservan su sección.
Índice nuevo staff_member/work_date: migración 0047 AddIndex, reversible con
0046 (RemoveIndex automático), sin alterar filas. Se aplica al actualizar por
el flujo existente que cierra otras versiones y respalda antes de migrar.
El instalador 1.4.2 conservado no incluye aún estos cambios de fuentes.
