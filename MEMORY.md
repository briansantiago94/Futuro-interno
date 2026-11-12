# Futuro Construcciones Web

- Repositorio: https://github.com/briansantiago94/Futuro-interno ; rama principal main.
- Copia de trabajo web: C:/Codex/Futuro-web. C:/Codex/Futuro interno contiene otra versión de escritorio. Copias originales en G:/Futuro interno - Claudio Mejorado/.
- Vercel: equipo brian-57b3, proyecto futurogaritapersonal; dominio canónico observado https://futurogarita.vercel.app.
- Django 5.2, PostgreSQL Supabase, Vanilla JS/CSS. Autenticación propia flota.AppUser; no usar django.contrib.auth.User para operadores.
- Cambio autorizado 2026-11-12: seis bloques del prompt maestro de Downloads, incluyendo despliegue. Instalar dependencias en .venv aislado fue autorizado explícitamente.
- Implementado: RLS/PUBLIC/roles Supabase, IP confiable Vercel, bootstrap sin reset de claves existentes; logout directo; Google reutilizable 12h con revocación por sesión/fingerprint.
- Respaldos: cloud/backups.py y backup_views.py; snapshot SQLite íntegro, JSON.gz, importación por ID en transacción con FK y secuencias. Rutas cloud sobrescriben las rutas de mantenimiento de escritorio. Acceso solo Santiago con administración.
- Importar conserva filas adicionales cloud y actualiza IDs coincidentes exactamente, incluyendo credenciales del escritorio; no importa sesiones/grants/config cloud. SQLite/JSON solo guardan referencias a adjuntos, no los binarios. Límite de subida: 4MB para respaldos y 3MB para adjuntos comunes; nunca ejecutar replace_database en PostgreSQL.
- UX: pastel oscuro, rail 64/260 sin desplazar main, modales móviles completos, normalización/deduplicación y selección por teclado, PWA también en login. Filtrar por prefijo de palabras evita que fer muestre Sin chofer.
- Validado: 286 regresiones de flota, 46 pruebas cloud, CI PostgreSQL OK; seis pruebas focalizadas actuales de backup, incluidas relaciones, fechas, decimales e idempotencia. Playwright con Edge instalado pasó revisión desktop/móvil y descarga real. MCP Playwright falla porque falta Chrome.
- Preview de Vercel no tiene DJANGO_SECRET_KEY; falla build por configuración del entorno, no por pruebas. No mezclar secretos de producción con Preview.
- Respaldo de producción previo generado en carpeta privada de configuración: 35 tablas, 260 registros. No versionar credenciales ni copias de datos.
- Entrega integrada en main mediante PR #6 (commit de merge 0b5da37). CI final con PostgreSQL y escritorio pasó. Migración cloud 0002 aplicada en producción: 36/36 tablas con RLS, cero tablas legibles por anon/authenticated y comparación de registros de negocio idéntica antes/después. Vercel publica automáticamente main; comprobar status/health al verificar futuras publicaciones.

- Fix de límite de subida (2026-11-12): la DB de escritorio tiene 3.416.064 bytes; el límite común de 3MB la rechazaba antes de importar. CloudGuard ahora permite 4MiB solo en las rutas de respaldo, mantiene 3MiB para adjuntos y conserva la autorización de Santiago. Vercel admite 4,5MB de cuerpo total, por lo que queda margen multipart. Cinco regresiones de límites y seis de backups pasaron; SQLite real validado en solo lectura: 11.335 registros.

- Fix de ingreso 500 tras importar (2026-11-12): logs de Vercel confirmaron que Supabase devolvía HTTP 400 al firmar una foto de usuario que solo existía en escritorio. AppUser.photo_url ahora resuelve la foto opcional una sola vez por instancia y devuelve vacío ante error de almacenamiento; seis plantillas de avatar usan iniciales como respaldo. No se borran referencias, usuarios ni datos. Tres regresiones cubren login, cabecera autenticada y foto disponible con una sola firma.
