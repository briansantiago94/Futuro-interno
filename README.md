<div align="center">

<img src="flota/static/flota/app-icon-tight.png" alt="Futuro Construcciones" width="112">

# Futuro Interno

### Ecosistema de Control Operativo, Flota y Asistencia

**De la garita a la obra. Del reloj biométrico a la web.**<br>
Una operación conectada: movimientos, personas, documentación y permisos en un mismo lugar.

[![Electron](https://img.shields.io/badge/Electron-1E293B?style=for-the-badge&logo=electron&logoColor=93C5FD)](desktop/)
[![Python](https://img.shields.io/badge/Python_3.12-1E293B?style=for-the-badge&logo=python&logoColor=FDE047)](requirements.txt)
[![Django](https://img.shields.io/badge/Django_5.2-1E293B?style=for-the-badge&logo=django&logoColor=86EFAC)](porteria/)
[![Vercel](https://img.shields.io/badge/Vercel-0F172A?style=for-the-badge&logo=vercel&logoColor=white)](vercel.json)
[![Supabase](https://img.shields.io/badge/Supabase-0F172A?style=for-the-badge&logo=supabase&logoColor=86EFAC)](cloud/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-0F172A?style=for-the-badge&logo=postgresql&logoColor=93C5FD)](DESPLIEGUE_VERCEL.md)
[![Google OAuth](https://img.shields.io/badge/Google_OAuth-26334D?style=for-the-badge&logo=google&logoColor=white)](cloud/security.py)
[![Desktop 2.0.0](https://img.shields.io/badge/Desktop-v2.0.0-86EFAC?style=for-the-badge&labelColor=1E293B&color=86EFAC)](desktop/package.json)

[**Abrir la web ↗**](https://futurogarita.vercel.app/) · [Guía de despliegue](DESPLIEGUE_VERCEL.md)

[Arquitectura](#arquitectura) • [Funciones](#funciones) • [Fichador Web](#fichador-web) • [Instalación](#instalacion)

</div>

---

<a id="funciones"></a>
## Una operación, seis frentes

<table>
<tr>
<td width="50%" valign="top">
<h3>🚚 Garita y flota</h3>
<p>Ingresos y egresos, viajes abiertos, odómetros, kilómetros recorridos y lógica de peajes por vehículo y obra.</p>
</td>
<td width="50%" valign="top">
<h3>🏷️ Smart inputs · Bubble-tags</h3>
<p>Remitos, choferes y destinos con etiquetas interactivas, sugerencias del historial, búsqueda y deduplicación de variantes.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>⏱️ Fichador Web</h3>
<p>Asistencia, personal y grupos; calendario responsivo, cruce de horarios e incorporación de fichadas del ZKTeco MB360.</p>
</td>
<td valign="top">
<h3>🎨 Una interfaz que acompaña</h3>
<p>Tema claro y oscuro pastel, sidebar colapsable, atajos para operadores, formularios móviles e instalación como web app desde el navegador.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>🏗️ Recepción y documentación</h3>
<p>Accesos externos, entregas de hormigón, proveedores, archivos de planillas y reportes exportables.</p>
</td>
<td valign="top">
<h3>🔐 Administración con control</h3>
<p>Permisos por acción, sesiones autenticadas, verificación Google para administrar usuarios, auditoría y respaldos compatibles con escritorio.</p>
</td>
</tr>
</table>

<a id="arquitectura"></a>
## Tres entornos, responsabilidades claras

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryTextColor":"#f1f5f9","textColor":"#f1f5f9","lineColor":"#64748b","clusterBkg":"#0f172a","clusterBorder":"#475569","titleColor":"#f1f5f9","edgeLabelBackground":"#26334d"}}}%%
flowchart TB
    subgraph LOCAL["🖥️ Desktop 2 · ventana de la web"]
        ELECTRON("Electron · misma base que la web"):::desktop
        QUEUE("Portería sin conexión · cola en el equipo"):::desktop
        ELECTRON --> QUEUE
    end
    BACKUP("Respaldos SQLite / JSON · descarga manual"):::data
    subgraph WEB["☁️ Cloud y Web · operación publicada"]
        BROWSER("Navegador / PWA · garita y administración"):::web
        SERVER("Django · Vercel Serverless"):::web
        PG[("Supabase PostgreSQL · RLS")]:::data
        GOOGLE("Google OAuth · propietario"):::auth
        BROWSER <-->|"HTTPS · sesión autenticada"| SERVER
        SERVER <--> PG
        GOOGLE -->|"Administración verificada · 10 min"| SERVER
    end
    subgraph DEVICE["⏱️ Asistencia biométrica · PC conectada al reloj"]
        MB360("ZKTeco MB360 · red local"):::device
        AGENT("fichador_pc · agente Windows + cola privada"):::device
        MB360 -->|"Lectura de fichadas"| AGENT
    end
    AGENT -->|"HTTPS autenticado · pendientes y reintentos"| SERVER
    ELECTRON <-->|"HTTPS · sesión autenticada"| SERVER
    QUEUE -.->|"Envío al volver internet"| SERVER
    SERVER -.->|"Exportación SQLite / JSON comprimido · manual"| BACKUP
    classDef desktop fill:#1e293b,stroke:#93c5fd,color:#f1f5f9,stroke-width:2px;
    classDef web fill:#0f172a,stroke:#86efac,color:#f1f5f9,stroke-width:2px;
    classDef data fill:#26334d,stroke:#c4b5fd,color:#f1f5f9,stroke-width:2px;
    classDef auth fill:#26334d,stroke:#fde047,color:#f1f5f9;
    classDef device fill:#1e293b,stroke:#fca5a5,color:#f1f5f9;
```

**Una sola base.** Desde la versión 2.0.0 la app de escritorio muestra la web publicada: navegador, teléfono y PC usan la misma base PostgreSQL. Sin internet, Portería sigue funcionando sin conexión y envía lo cargado al volver. Los datos de la versión local anterior (SQLite en `ProgramData`) quedan intactos y se pueden subir desde Configuración → "Importar un respaldo". La web exige autenticación: no ofrece ingreso anónimo automático para Garita. Google protege la administración y permite recuperar al propietario.

En Windows el programa se instala en `Program Files`, en el mismo lugar que las versiones anteriores. Cookies, caché y la cola sin conexión quedan separadas por cuenta de Windows. El instalador se arma en GitHub Actions (flujo **Escritorio Windows**).

<a id="fichador-web"></a>
## Fichador Web: del reloj al calendario

**Leer → encolar → confirmar.** El agente de la PC conectada al MB360 conserva las novedades en SQLite local y transmite únicamente pendientes al receptor web.

| En la PC del reloj | En la web |
| :--- | :--- |
| Lectura automática cada 10 segundos | Receptor HTTPS `POST /api/fichador/fichadas` |
| Envío automático cada 5 minutos si hay pendientes | Validación, autenticación de integración y protección contra duplicados |
| Cola persistente y reintentos sin borrar el reloj | Asistencia, importaciones y última recepción confirmada |
| Indicador de Windows con **Enviar fichadas** | Consulta desde navegador o PWA |

El módulo de asistencia vive en `flota/`; el agente se encuentra en **`fichador_pc/`**, no en un directorio llamado `fichador-web`. La última recepción web no equivale a presencia en línea del dispositivo.

[**Instalación, actualización y diagnóstico del agente →**](fichador_pc/LEEME.md)

<a id="instalacion"></a>
## Puesta en marcha

| Quiero… | Empezar por… |
| :--- | :--- |
| Usar el sistema publicado | [Futuro Construcciones Web](https://futurogarita.vercel.app/) |
| Configurar o desplegar la web | [Guía Vercel y PostgreSQL](DESPLIEGUE_VERCEL.md) |
| Conectar el MB360 desde la PC destino | [Guía del fichador](fichador_pc/LEEME.md) |
| Mantener la instalación Electron existente | [Instalación compartida Windows](INSTALACION_COMPARTIDA.md) |
| Revisar la política de copias locales | [Respaldos y concurrencia](RESPALDOS_Y_CONCURRENCIA_1.4.0.md) |

<details>
<summary><strong>🗂️ Explorar el árbol del proyecto</strong></summary>

```text
Futuro-interno/
├── cloud/                 # Sesiones, OAuth, RLS, almacenamiento y backups web
├── flota/                 # Modelos, formularios, vistas y asistencia
│   ├── fichador.py        # Receptor del agente biométrico
│   ├── services/          # Reglas operativas, sugerencias y respaldos
│   ├── static/flota/      # CSS, JavaScript, iconos y tema
│   └── templates/flota/   # Pantallas y componentes compartidos
├── fichador_pc/            # Agente Windows, instalador, indicador y pruebas
├── desktop/               # Electron, backend IPC, compilación e instalador
├── porteria/              # Configuración Django local y cloud
├── .github/workflows/     # Validación con PostgreSQL y Windows
├── manage_cloud.py        # Entrada de comandos para el perfil web
├── manage.py              # Entrada de comandos Django
├── tareas.py              # Tareas de desarrollo y distribución Electron
├── .env.example           # Nombres de configuración; sin secretos reales
└── vercel.json            # Build y función Django en Vercel
```

</details>

<details>
<summary><strong>⚙️ Variables del entorno web</strong></summary>

Configurar los valores reales fuera del repositorio. `.env.example` es una referencia; Django no carga ese archivo automáticamente.

```dotenv
DJANGO_SETTINGS_MODULE=porteria.settings_cloud
DJANGO_SECRET_KEY=
DATABASE_URL=
APP_ORIGIN=https://futurogarita.vercel.app
DJANGO_ALLOWED_HOSTS=futurogarita.vercel.app
DJANGO_CSRF_TRUSTED_ORIGINS=https://futurogarita.vercel.app
GOOGLE_ADMIN_EMAIL=
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_ADMIN_SUB=
```

- **PostgreSQL:** conexión remota con SSL. El perfil cloud admite el pooler transaccional de Supabase.
- **Google:** configurar la cuenta propietaria y el callback del dominio canónico. Verificación administrativa de 10 minutos.
- **Adjuntos:** almacenamiento privado S3 compatible o integración Supabase; variables y alternativas en [la guía cloud](DESPLIEGUE_VERCEL.md).
- **Fichador:** clave de integración independiente de las contraseñas de los usuarios; admite `FICHADOR_TOKEN` o aprovisionamiento con `configurar_fichador`.
- **Bootstrap:** los `*_PASSWORD_HASH` son hashes Django, no contraseñas en claro. Las claves existentes se conservan salvo restablecimiento explícito.

Preview necesita variables propias. No utilizar las credenciales ni los datos de producción para pruebas.

</details>

<details>
<summary><strong>🚀 Comandos de despliegue web</strong></summary>

Python **3.12**. Ejecutar con las variables correctas ya cargadas en el entorno y revisar el plan sobre una base de ensayo antes de producción.

```powershell
python -m pip install -r requirements.txt
python manage_cloud.py migrate --plan
python manage_cloud.py migrate --noinput
python manage_cloud.py check --deploy
python manage_cloud.py collectstatic --noinput
```

En la inicialización de perfiles, usar `bootstrap_cloud_users` con los hashes privados configurados. El comando `hardening_db` permite verificar/aplicar el endurecimiento RLS y su trigger automático.

Vercel utiliza `porteria.wsgi_cloud:application`. El build ejecuta `collectstatic`; las migraciones se aplican como operación administrativa, no en cada solicitud. El despliegue de producción está conectado a `main`.

</details>

<details>
<summary><strong>🧪 Desarrollo y validación aislada</strong></summary>

Para la web y el receptor, con un entorno de prueba independiente:

```powershell
$env:DJANGO_SETTINGS_MODULE = 'cloud.test_settings'
python manage.py test cloud flota.test_fichador --verbosity 2
python -m unittest discover -s fichador_pc -p 'test_*.py'
```

La CI añade PostgreSQL para comprobar el comportamiento real del backend. El cliente dispone de pruebas específicas de cola, reintentos e integración con Windows.

El desarrollo del escritorio utiliza las tareas existentes:

```powershell
python tareas.py preparar
python tareas.py escritorio
python tareas.py pruebas
python tareas.py instalador
```

Usar un `FUTURO_DATA_DIR` temporal para el desarrollo local; nunca apuntar las pruebas a datos operativos. Los detalles de empaquetado y actualización están en las guías enlazadas.

</details>

---

<div align="center">

**Futuro Construcciones**<br>
Control operativo con continuidad, trazabilidad y una interfaz pensada para quienes trabajan en la garita.

[Web](https://futurogarita.vercel.app/) • [Despliegue](DESPLIEGUE_VERCEL.md) • [Fichador](fichador_pc/LEEME.md)

</div>
