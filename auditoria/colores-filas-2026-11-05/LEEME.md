# Ajuste de colores de tablas — 05/11/2026

- La fila con el puntero o con foco de teclado usa azul suave (#EAF4FC), incluida la columna fija de acciones.
- La fila de observaciones conserva su fondo neutro y no cambia con la selección de la fila principal.
- Los registros eliminados conservan su color de advertencia.
- Cambio limitado a styles.css; no modifica registros ni requiere migraciones.

Verificación realizada en Chromium de Electron 44: estados normales, hover forzado y foco real de teclado; comparación de estilos calculados de cada celda y de la observación. Resultado: aprobado. Evidencia: verificacion.json y verificar.cjs.

Distribución: desktop/release/Futuro-Construcciones-Setup-1.2.3.exe. El empaquetador verifica que los estáticos coincidan con los del proyecto. No se instaló sobre los datos reales.
