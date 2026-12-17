# Futuro Control de Acceso en Vercel

Esta rama agrega un perfil web separado. La aplicación Electron, su instalador, SQLite y los datos de ProgramData no se modifican ni se sincronizan automáticamente con internet.

## Arquitectura y límites

Django 5.2 conserva modelos, formularios y lógica de negocio. El cambio mínimo para la web es PostgreSQL remoto (Neon o Supabase), sesiones en PostgreSQL y almacenamiento privado S3 compatible para archivos. `/tmp` contiene únicamente vistas previas y respaldos descargables temporales; PostgreSQL sigue siendo la fuente de los datos. No se crean bases ni se ejecutan migraciones al atender solicitudes. El propietario puede descargar respaldos SQLite/JSON e importar datos del escritorio desde Configuración, siempre con verificación de Google vigente. Mantenga además respaldos/PITR del proveedor de PostgreSQL y del bucket.

Las pantallas y `/api/` se sirven en el mismo origen. No hay CORS: `django-cors-headers` se quitó. Los accesos HTTPS salientes a PostgreSQL, Google y S3 se hacen desde el servidor; CORS no corrige contraseñas incorrectas, DNS, restricciones del proveedor o límites de conexión. Use la URL de conexión agrupada (pooler) del proveedor, SSL y una región cercana a Vercel. Con el pooler transaccional (puerto 6543) la conexión se reutiliza 60 s entre solicitudes; con conexión directa se cierra. Se desactivan cursores de servidor y sentencias preparadas para compatibilidad con poolers de transacciones.

## Variables exactas: Vercel > Settings > Environment Variables

Marque como Sensitive los secretos. Configure Production y, para probar, Preview con otra base/bucket y otro origen. No use prefijos públicos como NEXT_PUBLIC_. El archivo `.env.example` contiene únicamente nombres y valores no secretos. Vercel no necesita un `.env` versionado.

| Variable | Valor o propósito |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `porteria.settings_cloud` |
| `DJANGO_SECRET_KEY` | Secreto aleatorio estable, mínimo 32 caracteres; no cambiar en cada build |
| `DATABASE_URL` | URL PostgreSQL con SSL del pooler de Neon/Supabase; nunca SQLite |
| `APP_ORIGIN` | `https://futurointerno.app` |
| `DJANGO_ALLOWED_HOSTS` | `futurointerno.app,futurogaritapersonal.vercel.app` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://futurointerno.app,https://futurogaritapersonal.vercel.app` |
| `GOOGLE_ADMIN_EMAIL` | `<correo del propietario>` |
| `GOOGLE_CLIENT_ID` | ID del cliente OAuth de tipo aplicación web |
| `GOOGLE_CLIENT_SECRET` | Secreto de ese cliente OAuth |
| `GOOGLE_ADMIN_SUB` | **Obligatorio.** Identificador Google estable del propietario. Sin él la verificación se rechaza con 503 y la respuesta muestra el valor a cargar |
| `DJANGO_CONN_MAX_AGE` | Opcional. Por defecto 60 s con el pooler transaccional (puerto 6543) y 0 con conexión directa |
| `S3_ENDPOINT_URL` | Endpoint HTTPS S3 del almacenamiento, por ejemplo el endpoint S3 que muestra Supabase |
| `S3_REGION` | Región indicada por el proveedor |
| `S3_BUCKET_NAME` | Bucket privado, sin lectura pública |
| `S3_ACCESS_KEY_ID` | Credencial S3 del servidor |
| `S3_SECRET_ACCESS_KEY` | Secreto S3 del servidor |

Los cinco valores S3 se necesitan para subir y leer adjuntos; si faltan, las cargas se rechazan con 503 en vez de perderse en disco efímero. Se generan enlaces de descarga firmados de cinco minutos. El máximo conjunto por carga es 3 MB para dejar margen al límite de solicitudes de las funciones. Las planillas mayores deberán dividirse; subir archivos grandes directamente al bucket requeriría otro flujo.

**Sólo inicialización desde una PC confiable**, no son necesarios en las funciones Vercel: `GARITA_PASSWORD_HASH`, `SANTIAGO_PASSWORD_HASH`, `KEVIN_PASSWORD_HASH`. Son hashes Django, nunca las claves en claro. Un archivo local privado, fuera del repositorio, contiene los hashes preparados para las claves solicitadas. No lo publique. Después de inicializar, la tabla de usuarios es la fuente de credenciales; volver a ejecutar el comando no resetea ninguna clave.

## Google: configuración obligatoria

1. En Google Cloud Console cree o seleccione un proyecto y configure Google Auth Platform / pantalla de consentimiento. Si está en modo de prueba, agregue `<correo del propietario>` como usuario de prueba.
2. Cree credenciales OAuth **Aplicación web**. Origen autorizado: `https://futurointerno.app`.
3. URI de redirección autorizada exacta: `https://futurointerno.app/api/auth/google/callback`.
4. Copie ID y secreto a Vercel. No envíe el secreto por chat. Para Preview use un origen fijo permitido y registre su callback correspondiente.
5. Pruebe que la cuenta propietaria autorice y que cualquier otra cuenta sea rechazada. Cada operación inicia una nueva selección/verificación de cuenta y exige un ID token recién emitido y vinculado a esa solicitud. Google puede reutilizar su sesión ya iniciada; no se promete que vuelva a pedir la contraseña de Google en cada operación.

El flujo utiliza código OAuth con PKCE, state/nonce de un uso, validación del token por el SDK oficial y correo verificado exacto y `sub` obligatorio. No se almacenan tokens de acceso ni de refresco de Google. La autorización se vincula al operador y a la sesión, dura 10 minutos y permite varios guardados del panel de usuarios y el uso de respaldos. Cambiar de usuario o cerrar sesión la revoca. Cambiar clave, estado o permisos revoca las sesiones anteriores del operador afectado. Un rol `admin` histórico no evita la autorización de Google. Las rutas antiguas de edición quedan bloqueadas y Django admin no se publica. Las bajas se realizan deshabilitando la cuenta para conservar referencias y auditoría.

## Preparación inicial de una base nueva

Haga esto antes de enviar tráfico a producción. No use la base de producción para pruebas automatizadas.

```powershell
Set-Location '<carpeta del proyecto>'
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# Cargue las variables de .env.example en el entorno del proceso.
# Para migrar, DATABASE_URL debe ser la conexión DIRECTA SSL del proveedor.
$env:DJANGO_SETTINGS_MODULE = 'porteria.settings_cloud'
.\.venv\Scripts\python.exe manage_cloud.py migrate --noinput
# Cargue los tres *_PASSWORD_HASH del archivo privado en este proceso.
.\.venv\Scripts\python.exe manage_cloud.py bootstrap_cloud_users
.\.venv\Scripts\python.exe manage_cloud.py check --deploy
```

Los archivos `.env` no se cargan automáticamente en PowerShell: el archivo privado generado incluye un script que carga los valores en el proceso sin imprimirlos. No ejecute el bootstrap dentro del build, ni lo convierta en endpoint público. Antes de inicializar se deniega el login, incluso si las migraciones históricas sembraron perfiles. El bootstrap fija una sola vez Garita, Santiago y Kevin como operadores con clave obligatoria y deshabilita perfiles históricos adicionales. Úselo sobre una base web nueva o una copia revisada; conserve un respaldo antes de cualquier importación.

## GitHub → Vercel

1. Revise la rama `codex/vercel-persistencia-auth` / su PR. No copie el perfil web al instalador Electron.
2. Cree una base PostgreSQL de Preview y un bucket privado. Cargue variables con origen de Preview autorizado. Ejecute migraciones y bootstrap desde su PC, con la conexión directa.
3. En Vercel confirme que el proyecto apunta a `briansantiago94/Futuro-interno`, con Root Directory en la raíz y Framework Preset **Django**. Quite overrides viejos de builds/rewrite o comandos que lancen Electron/SQLite. Python 3.12 está fijado en `pyproject.toml`.
4. El entrypoint es `porteria.wsgi_cloud:application`; `vercel.json` configura la función y excluye escritorio, respaldos y secretos. Los assets de Django se publican mediante el soporte nativo de Vercel. No se requieren túneles ni servidores públicos adicionales.
5. Despliegue la rama como Preview y complete la verificación de abajo. GitHub Actions incluye pruebas con PostgreSQL 17 y regresiones de escritorio.
6. Prepare una base y bucket independientes para Production, cargue allí las variables, inicialice y compruebe los dominios/certificados en Vercel > Settings > Domains. Verifique DNS del dominio personalizado; un fallo DNS no se resuelve con CORS.
7. Sólo después de verificar Preview, integre la rama y publique en Production. Cualquier cambio de variables requiere un nuevo deployment. Use preferentemente `futurointerno.app`: el alias se redirige al dominio canónico antes de iniciar sesión para que el callback use la misma cookie.

## Endpoints y prueba de funcionamiento

| Método / ruta | Uso |
|---|---|
| GET `/api/health` | Salud del proceso, no demuestra conectividad con PostgreSQL |
| GET `/api/auth/csrf` | Obtener `csrfToken` para el encabezado `X-CSRFToken` |
| POST `/api/auth/login` | JSON `username`, `password`; crea sesión en cookie HTTP-only Secure |
| GET `/api/auth/session` | Usuario actual y token CSRF actualizado después del login |
| POST `/api/auth/logout` | Cierra la sesión en el servidor; exige CSRF |
| GET `/api/auth/google/start?action=...` | Inicia autorización de una acción de administración válida |
| GET `/api/auth/google/callback` | Callback de Google; verifica propietario y entrega autorización de administración por 10 minutos |
| POST `/api/admin/users` | Crear usuario; exige sesión, permiso, CSRF y autorización Google |
| POST `/api/admin/users/<id>` | Cambiar clave, permisos o estado; mismas cuatro comprobaciones |

La cookie no se entrega a JavaScript. En un cliente del mismo origen use `credentials: 'same-origin'`, primero obtenga el token CSRF y luego envíe JSON con ese encabezado. Tras el login solicite un token nuevo porque Django lo rota. El formulario `/ingresar/` hace ese trabajo automáticamente. Los formularios para administrar usuarios se abren desde `/usuarios/`.

Comprobaciones antes de producción:

- Ingresar con cada operador; contraseña incorrecta rechazada; ningún contenido interno accesible sin sesión.
- Abrir otra pestaña/navegador: los datos guardados se conservan. Volver a desplegar y verificar el mismo registro y adjunto; esto prueba persistencia fuera de la función.
- Cambiar permisos o contraseña exige Google propietario. Otra cuenta, callback repetido y autorización vencida deben fallar. Varios guardados con la misma sesión verificada deben funcionar.
- Mantener una sesión abierta en otro navegador y cambiar su contraseña: debe perder autorización en la siguiente solicitud.
- Guardar datos desde dos navegadores y comprobar consistencia en PostgreSQL. No existe sincronización automática con el SQLite del escritorio.
- Probar descarga firmada y planilla con vista previa. Un bucket privado no debe exponer archivos sin autorización.
- Ejecutar `python manage.py test cloud --settings=cloud.test_settings`; para PostgreSQL local/CI fijar `DATABASE_TEST_URL` a una base descartable con permiso para crear la base de pruebas. Ejecutar regresiones de escritorio aparte: `python manage.py test flota`.

## Datos existentes, actualizaciones y reversión

No se copiaron ni subieron bases reales. Para conservar información previa, obtenga un respaldo consistente de SQLite por su API de backup o con la aplicación detenida. Exporte datos de negocio mediante Django, revise relaciones, fechas, secuencias y adjuntos en una base PostgreSQL de ensayo. No importe sesiones ni credenciales históricas por encima de los perfiles inicializados. La migración de datos reales se realiza como una operación aparte, con validación del inventario y respaldo previo.

Antes de actualizar, cree una instantánea PostgreSQL y conserve el bucket/versionado. Las migraciones de esta rama añaden tablas `cloud` y no eliminan tablas de negocio. Si falla el despliegue, vuelva al deployment web anterior desde Vercel y conserve la base/bucket para diagnóstico. No haga rollback de datos restaurando una instantánea antigua si ya hay operaciones nuevas sin acordar cómo preservarlas. Volver al escritorio usa su SQLite original intacto, pero no incluye las nuevas operaciones web.

## Fuentes oficiales

- [Django en Vercel: entrypoint, assets y variables](https://vercel.com/docs/frameworks/full-stack/django)
- [OpenID Connect de Google](https://developers.google.com/identity/openid-connect/openid-connect)
- [Referencia OIDC: autenticación e identidad](https://developers.google.com/identity/openid-connect/reference)
- [Conexión agrupada de Neon](https://neon.com/docs/connect/connection-pooling)
- [Autenticación S3 de Supabase Storage](https://supabase.com/docs/guides/storage/s3/authentication)

## Preparación local entregada y evidencia

Los hashes iniciales y una clave aleatoria estable están en un archivo privado fuera del repositorio (`valores-iniciales.json`). Para cargarlos sin imprimirlos:

```powershell
. '<carpeta privada>\Cargar entorno.ps1'
```

Luego configure `DATABASE_URL` con la conexión directa real antes de migrar e inicializar. No sobrescriba el secreto de un despliegue existente sin planificar la invalidación de sesiones.

Validación local: pruebas web con datos descartables y 286 regresiones de escritorio aprobadas; configuración real comprobada para PostgreSQL, sesiones DB y cookies Secure; configuración Vercel contrastada con su esquema oficial. `check --deploy` conserva tres avisos deliberados: HSTS sin abarcar todos los subdominios ni inscripción preload, y frames SAMEORIGIN necesarios para los formularios internos. No se han comprobado credenciales reales PostgreSQL/S3, Google ni un build/deployment Vercel. El workflow incluido prueba PostgreSQL cuando se ejecute en GitHub.

Desde este entorno no se pudo resolver el dominio personalizado y el alias respondió HTTP 400. Son observaciones de esta conexión: no confirman la causa del fallo del sitio. Revise DNS y registros del deployment antes de atribuirlo exclusivamente a la base de datos.


### Protección de la API pública de Supabase

La aplicación accede a PostgreSQL desde Django; no utiliza la API pública de Supabase para leer tablas. Después de cada migración, el perfil web revoca permisos de los roles API `anon` y `authenticated` sobre las tablas/secuencias del esquema público y activa RLS sobre las tablas Django sin crear políticas públicas. La conexión del servidor debe ser propietaria de las tablas (la conexión PostgreSQL provista por Supabase), de modo que conserve su acceso. Nunca entregue la clave `service_role` ni la conexión PostgreSQL al navegador. No conecte una base compartida con otras aplicaciones que dependan de esos roles API.


### Integración Supabase administrada por Vercel

Se admite `POSTGRES_URL`, inyectada por la integración, como alternativa a `DATABASE_URL`. Se eliminan únicamente los metadatos `supa`, `pgbouncer`, `connection_limit` y `pool_timeout`, que no son parámetros de libpq. El runtime usa el pooler y la inicialización utiliza `POSTGRES_URL_NON_POOLING` (pooler en modo sesión). El despliegue actual puede fijar `APP_ORIGIN=https://futurogaritapersonal.vercel.app` mientras se valida el DNS del dominio personalizado; su callback Google correspondiente es `https://futurogaritapersonal.vercel.app/api/auth/google/callback`.


### Adjuntos con la integración Supabase existente

El bucket privado `futuro-adjuntos` está en la misma instancia gratuita. Si no se configuran claves S3 independientes, el perfil usa las variables que Vercel ya recibe de Supabase (`SUPABASE_URL`, `SUPABASE_ANON_KEY` o `NEXT_PUBLIC_SUPABASE_ANON_KEY`, y `SUPABASE_SERVICE_ROLE_KEY`). `SUPABASE_STORAGE_BUCKET` y `SUPABASE_STORAGE_REGION` son opcionales; sus valores predeterminados coinciden con el recurso creado. No hace falta introducir nuevas credenciales.

La comunicación S3 autenticada ocurre sólo en el servidor. Los enlaces de lectura se solicitan a la API Storage y llevan tokens de objeto válidos por cinco minutos. No se envían al navegador URLs S3 que incluyan el token de servicio en su query. El bucket rechaza acceso público y archivos mayores de 3 MB. Se verifican carga, lectura, descarga firmada y rechazo de acceso anónimo antes de habilitarlo.

## Respaldos web y endurecimiento (2026-11-12)

- `python manage_cloud.py migrate cloud 0002` aplica RLS y revoca PUBLIC, anon y authenticated; `hardening_db` permite repetir el endurecimiento. No cambia registros de negocio.
- La descarga genera un snapshot PostgreSQL consistente con todas las tablas de modelos Django, índices y metadatos de migraciones. El SQLite se elimina al cerrar la respuesta. JSON comprimido contiene datos de flota compatibles con los serializadores de Django.
- La importación exige al propietario autenticado y verificado con Google con administración, CSRF, confirmación IMPORTAR y almacenamiento privado para guardar una copia previa. Límite de respaldos: 4 MB por solicitud (adjuntos comunes: 3 MB); use JSON comprimido si corresponde.
- SQLite se abre solo para lectura, valida integridad, relaciones y esquema. Se importa por ID en una transacción con lotes de hasta 500 registros, conservando UUID, fechas UTC, decimales, booleanos y relaciones; al final se verifican FK y secuencias. Una incompatibilidad revierte la importación completa.
- Los IDs coincidentes se actualizan; los registros cloud adicionales se conservan. No se importan sesiones Django, grants de Google ni configuración cloud. Los usuarios y sus credenciales de escritorio sí se copian: verificar antes de confirmar.
- Cada descarga y cada importación guardan además una copia en `respaldos/` del bucket privado, que rechaza objetos de más de 3 MB. La copia se comprime con gzip (`.sqlite3.gz`; el JSON ya llega comprimido) y, si aún supera 2,5 MB, se divide en partes `.parte001-de-00N`, `.parte002-de-00N`, etc. Si falla una parte, se borran las ya subidas para no dejar copias incompletas; `last_backup.storage_parts` registra los nombres guardados. Para recuperarla, concatene las partes en orden y descomprima: `cmd /c copy /b respaldo.sqlite3.gz.parte001-de-002+respaldo.sqlite3.gz.parte002-de-002 respaldo.sqlite3.gz` y luego `python -c "import gzip,shutil;shutil.copyfileobj(gzip.open('respaldo.sqlite3.gz'),open('respaldo.sqlite3','wb'))"`.
- Los archivos adjuntos binarios no viven dentro de SQLite: deben estar disponibles en el bucket privado con los nombres referenciados.
- Preview requiere variables propias, incluida DJANGO_SECRET_KEY. No copiar las credenciales de producción a Preview para resolver un build.

## Administración original y recuperación del propietario

`/usuarios/` usa la tabla y modales originales. Los guardados requieren verificación Google válida 10 minutos. `/oauth/google/iniciar/` permite recuperar Santiago con el correo Google propietario configurado, incluso sin sesión local; no admite redirecciones externas. Santiago mantiene identidad, rol admin, estado activo y permisos heredados completos en cloud, incluso tras una importación. No almacenar contraseñas en el código.

Aplicar `python manage_cloud.py migrate cloud` antes de publicar: 0003 repara Santiago y 0004 instala `futuro_rls_auto_enable`. `bootstrap_cloud_users` repara permisos incluso si ya existe Provision; las claves existentes solo se cambian con `--force-passwords` o rescate explícito de Santiago, usando hashes privados de entorno.

## Endurecimiento de seguridad (2026-12-09)

- **Propietario:** se identifica por el campo `is_owner`, no por el nombre "Santiago". La migración `flota.0049` lo asigna al Santiago existente; renombrar o crear otro usuario con ese nombre no otorga privilegios.
- **Contraseña inicial pública (`1573`):** las migraciones históricas la sembraban y el repositorio es público. La migración `0049` marca esas cuentas con `must_change_password`: en el escritorio sólo permiten definir una nueva; en la web nunca abren sesión. `bootstrap_cloud_users` las reemplaza con los `*_PASSWORD_HASH` del entorno aunque la base ya esté inicializada. **Verificá que ninguna cuenta de producción siga con esa clave.**
- **Login web:** lista de perfiles con foto (decisión del propietario, 2026-12-09). Se omiten las cuentas con la contraseña inicial pública. La página no escribe en la base y el límite de intentos por cuenta sigue activo.
- **Respaldos:** exigen verificación de Google vigente. El archivo descargable no incluye hashes de contraseña, secretos MFA, sesiones ni verificaciones de Google. Importar nunca cambia credenciales, roles, permisos ni la propiedad: las cuentas nuevas llegan deshabilitadas y sin permisos, y se habilitan desde el panel de usuarios. La copia interna previa a una importación conserva los hashes y queda sólo en el almacenamiento privado.
- **Fichador:** el receptor responde en cualquier host de `DJANGO_ALLOWED_HOSTS` (no sólo en `APP_ORIGIN`), descarta fechas anteriores a 2015 o futuras sin bloquear al agente, registra la IP de origen y limita los tokens inválidos a 20 cada 10 minutos por IP. Configurá un Comm Key en el MB360 y en `clave_reloj`; el agente avisa si falta.
- **Cabeceras:** CSP sin scripts en línea, `Permissions-Policy`, HSTS con subdominios y preload.

## Notificaciones push

- Las claves VAPID se derivan de `DJANGO_SECRET_KEY`; no hay variables extra. Opcionalmente se pueden fijar
  `VAPID_PUBLIC_KEY` y `VAPID_PRIVATE_KEY` (base64url). Cambiar la clave secreta obliga a reactivar las
  notificaciones en cada teléfono.
- Los avisos por tiempo (vehículo afuera, fichador sin señal) los dispara `pg_cron` de Supabase cada 5 minutos
  con un POST a `/api/notificaciones/revisar`. La clave vive en la bóveda de Supabase (`flota_notify_token`) y la
  web la valida con la función `public.flota_notify_token_ok`, sin exponerla. `NOTIFY_CRON_TOKEN`, si se define,
  reemplaza esa validación.
