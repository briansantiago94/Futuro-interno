# Corrección de impresión — 05/11/2026

Causa confirmada: la ventana de impresión compartía la sesión principal. Su filtro de solicitudes rechazaba el documento data:text/html y Electron devolvía ERR_BLOCKED_BY_CLIENT, incluyendo el reporte completo en el mensaje de error.

Solución: sesión de memoria independiente para impresión; solo se permite la URL exacta del documento en el marco principal de su propia ventana. Se bloquean recursos externos, archivos, subrecursos y ventanas adicionales. JavaScript desactivado, sandbox y aislamiento conservados. Se revoca el permiso y se cierra la ventana al terminar, cancelar o fallar. Los errores de carga muestran un mensaje breve sin el contenido del reporte.

Pruebas: fallo reproducido en Electron 44 antes de editar. Tras el cambio, carga real del documento y llamada a la función de impresión aprobadas, con cierre de ventana y revocación del documento. La llamada final a la impresora se simuló: no se imprimieron documentos físicos ni se comprobó un dispositivo específico.

17 pruebas JavaScript aprobadas, incluyendo aislamiento, permisos, recursos bloqueados mientras el documento está activo, cancelación, fallo de carga, validación de tamaño y concurrencia. Se verificó también que main.js dentro del paquete coincide byte a byte con el archivo corregido.

Distribución: Futuro-Construcciones-Setup-1.2.4.exe. No requiere migraciones nuevas ni modifica datos del usuario.
