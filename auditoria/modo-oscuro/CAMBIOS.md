# Modo oscuro — código aplicado

Código madre: F:\Futuro interno - Claudio Mejorado\Futuro interno. 25 pruebas JavaScript y 9 pruebas Django de diseño/catálogos aprobadas. Persistencia e iframe comprobados en navegador. No se modificaron migraciones ni datos.

El archivo theme.js se carga antes de la hoja CSS en base.html y login.html para evitar FOUC; app.js enlaza el botón y anuncia el cambio. El tema del documento también colorea la barra de Electron mediante CSS.

## base.html completo

```html
{% load static tz %}{% get_current_timezone as TIME_ZONE %}
<!doctype html>
<html lang="es">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="color-scheme" content="light dark">
    <title>{% block title %}Futuro Construcciones{% endblock %}</title>
    <link rel="icon" href="{% static 'flota/brand-logo.png' %}">
    <script src="{% static 'flota/theme.js' %}"></script>
    <link rel="stylesheet" href="{% static 'flota/styles.css' %}?v=dark-1">
</head>
<body data-page="{{ request.resolver_match.url_name }}" data-time-zone="{{ TIME_ZONE }}" data-server-time="{% now 'U' %}">
    {% include "flota/_desktop_titlebar.html" %}
    <a class="skip-link" href="#main-content">Ir al contenido</a>
    <header class="app-header" data-app-header>
        <div class="topbar">
            <button class="header-icon nav-toggle" type="button" aria-expanded="false" aria-controls="main-nav" data-nav-toggle>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg>
                <span class="sr-only">Menú</span>
            </button>
            <a class="brand" href="{% url 'index' %}">
                <span class="brand-mark" aria-hidden="true"><img class="brand-logo-image" src="{% static 'flota/brand-logo.png' %}" alt=""></span>
                <span class="brand-name">Futuro Construcciones</span>
            </a>
            <div class="live-clock" data-live-clock>
                <span class="live-clock-date" data-clock-date></span>
                <time class="live-clock-time" data-clock-time>--:--:--</time>
            </div>
            <div class="header-actions">
                <button type="button" class="header-icon theme-toggle" data-theme-toggle aria-label="Cambiar a modo oscuro" title="Cambiar tema" aria-pressed="false">
                    <svg class="icon-moon" viewBox="0 0 24 24" stroke="currentColor" aria-hidden="true"><path d="M20.5 13A8.5 8.5 0 0 1 11 3.5 8.5 8.5 0 1 0 20.5 13Z"/></svg>
                    <svg class="icon-sun" viewBox="0 0 24 24" stroke="currentColor" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></svg>
                </button>
                {% if request.app_user.can_open_menus %}
                    {% with unread=request.app_user.unread_notification_count %}
                    <a class="header-icon" href="{% url 'notifications' %}" aria-label="Notificaciones{% if unread %}: {{ unread }} sin leer{% endif %}" title="Notificaciones">
                        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.5 9.5a5.5 5.5 0 0 1 11 0c0 5.5 2.5 7 2.5 7H4s2.5-1.5 2.5-7Z"/><path d="M10 20a2.2 2.2 0 0 0 4 0"/></svg>
                        {% if unread %}<span class="count-badge" aria-hidden="true">{{ unread }}</span>{% endif %}
                    </a>
                    {% endwith %}
                    <details class="header-menu settings-menu" data-hide-if-empty>
                        <summary class="header-icon" aria-label="Configuración" title="Configuración">
                            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9.5 3-.6 2.3-1.6.9L5 5.6 2.5 10l1.7 1.7v1.8L2.5 15 5 19.4l2.3-.6 1.6.9.6 2.3h5l.6-2.3 1.6-.9 2.3.6 2.5-4.4-1.7-1.5v-1.8l1.7-1.7L19 5.6l-2.3.6-1.6-.9L14.5 3z"/><circle cx="12" cy="12.5" r="3.2"/></svg>
                        </summary>
                        <div class="menu-panel">
                            <p class="menu-heading">Configuración</p>
                            <a href="{% url 'vehicle_list' %}">Vehículos</a>
                            <a href="{% url 'catalog_list' %}" data-nav-match="/choferes/ /obras/">Choferes y obras</a>
                            <a href="{% url 'supplier_catalog' %}">Proveedores habituales</a>
                            <a href="{% url 'user_list' %}">Usuarios</a>
                            <a href="{% url 'spreadsheet_list' %}">Archivos</a>
                            <a href="{% url 'database_export' %}" data-nav-match="/configuracion/importar-base/ /configuracion/restaurar-respaldo/">Respaldo</a>
                        </div>
                    </details>
                {% endif %}
                <details class="header-menu user-menu">
                    <summary class="user-trigger" aria-label="Usuario: {{ request.app_user.display_name|default:'Usuario' }}">
                        {% if request.app_user.photo %}
                            <img class="avatar small" src="{{ request.app_user.photo.url }}" alt="">
                        {% else %}
                            <span class="avatar small" aria-hidden="true">{{ request.app_user.initials|default:"U" }}</span>
                        {% endif %}
                        <span class="user-name">{{ request.app_user.display_name|default:"Usuario" }}</span>
                    </summary>
                    <div class="menu-panel">
                        <p class="menu-heading">{{ request.app_user.display_name|default:"Usuario" }}</p>
                        {% if request.app_user.can_open_menus %}
                            <a href="{% url 'user_photo_change' %}">Mi foto</a>
                            <a href="{% url 'password_change' %}">Mi contraseña</a>
                        {% endif %}
                        {% if web_mode %}
                        {% if not request.app_user.can_open_menus %}<a href="{% url 'password_change' %}">Mi contraseña</a>{% endif %}
                        <form method="post" action="{% url 'logout' %}">{% csrf_token %}{% operation_token %}<button class="button" type="submit">Cerrar sesión</button></form>
                        {% else %}<a href="{% url 'logout' %}">Cambiar usuario</a>{% endif %}
                    </div>
                </details>
            </div>
        </div>
        <nav class="nav" id="main-nav" aria-label="Navegación principal" data-nav>
            <a class="nav-link nav-home" href="{% url 'index' %}">Inicio</a>
            <details class="nav-group sidebar-module" data-sidebar-module data-hide-if-empty>
                <summary class="module-heading" id="nav-porteria"><span>Flota<span class="module-description">Salidas, entradas y peajes</span></span></summary>
                <div class="module-links">
                    <a class="nav-link" href="{% url 'departure_create' %}">Registrar salida</a>
                    <a class="nav-link" href="{% url 'entry_list' %}">Registrar entrada</a>
                    <a class="nav-link" href="{% url 'full_history' %}" data-nav-match="/historial/ /movimientos/">Historial de movimientos</a>
                    {% if request.app_user.can_open_menus %}
                    <a class="nav-link" href="{% url 'toll_dashboard' %}">Peajes y cargas</a>
                    <a class="nav-link" id="nav-reportes" href="{% url 'reports_dashboard' %}">Reportes de vehículos</a>
                    {% endif %}
                </div>
            </details>
            {% if request.app_user.can_open_menus %}
            <details class="nav-group sidebar-module" data-sidebar-module data-hide-if-empty>
                <summary class="module-heading" id="nav-obras"><span>Recepción<span class="module-description">Visitas y entregas de materiales</span></span></summary>
                <div class="module-links">
                    <a class="nav-link" href="{% url 'access_history' %}">Accesos externos</a>
                    <a class="nav-link" href="{% url 'concrete_dashboard' %}">Entregas de hormigón</a>
                    <a class="nav-link" href="{% url 'supplier_dashboard' %}">Entregas de proveedores</a>
                    <a class="nav-link" href="{% url 'access_report_monthly' %}">Reporte mensual de accesos</a>
                    <a class="nav-link" href="{% url 'access_report_yearly' %}">Reporte anual de accesos</a>
                </div>
            </details>
            <details class="nav-group sidebar-module" data-sidebar-module data-hide-if-empty>
                <summary class="module-heading" id="nav-personal"><span>Personal<span class="module-description">Asistencia y horas trabajadas</span></span></summary>
                <div class="module-links">
                    <a class="nav-link" href="{% url 'attendance_dashboard' %}">Control de asistencia</a>
                    <a class="nav-link" href="{% url 'reports_dashboard' %}?section=asistencia">Reportes de asistencia</a>
                </div>
            </details>
            <details class="nav-group sidebar-module" data-sidebar-module data-hide-if-empty>
                <summary class="module-heading" id="nav-configuracion"><span>Administración<span class="module-description">Catálogos y configuración</span></span></summary>
                <div class="module-links">
                    <a class="nav-link" href="{% url 'vehicle_list' %}">Catálogo de vehículos</a>
                    <a class="nav-link" href="{% url 'catalog_list' %}" data-nav-match="/choferes/ /obras/">Choferes y obras</a>
                    <a class="nav-link" href="{% url 'supplier_catalog' %}">Proveedores habituales</a>
                    <a class="nav-link" href="{% url 'user_list' %}">Usuarios y permisos</a>
                    <a class="nav-link" href="{% url 'spreadsheet_list' %}">Planillas e importaciones</a>
                    <a class="nav-link" href="{% url 'database_export' %}" data-nav-match="/configuracion/importar-base/ /configuracion/restaurar-respaldo/">Copias de seguridad</a>
                </div>
            </details>
            {% endif %}
        </nav>
    </header>

    {% include "flota/_messages.html" %}
    <div class="update-indicator" role="status" aria-live="polite" hidden><span class="loading-spinner" aria-hidden="true"></span><span>Actualizando…</span></div>
    <main class="page{% block page_class %}{% endblock %}" id="main-content" tabindex="-1">
        {% block content %}{% endblock %}
    </main>
    <div class="sr-only" aria-live="polite" data-live-announcer></div>
    <script src="{% static 'flota/controls.js' %}"></script>
    {{ permission_routes|json_script:"user-permission-routes" }}
    <script src="{% static 'flota/permissions.js' %}"></script>
    <script src="{% static 'flota/app.js' %}?v=dark-1"></script>
    <script src="{% static 'flota/full-history.js' %}"></script>
    <script src="{% static 'flota/desktop-shell.js' %}"></script>
</body>
</html>

```

## Inicialización anterior a estilos: theme.js

```javascript
/* Runs before styles: apply the stored, inherited or system theme before first paint. */
(() => {
    const key = "futuro-theme";
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const read = () => { try { return window.localStorage.getItem(key); } catch { return null; } };
    const inherited = () => {
        try { return window.parent !== window && window.parent.FuturoTheme ? window.parent.FuturoTheme.get() : null; }
        catch { return null; }
    };
    const preferred = () => {
        const value = inherited() || read();
        return value === "dark" || value === "light" ? value : media.matches ? "dark" : "light";
    };
    const apply = (theme) => {
        const dark = theme === "dark";
        if (dark) document.documentElement.dataset.theme = "dark";
        else delete document.documentElement.dataset.theme;
        document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
            const label = dark ? "Cambiar a modo claro" : "Cambiar a modo oscuro";
            button.setAttribute("aria-label", label);
            button.setAttribute("title", label);
            button.setAttribute("aria-pressed", String(dark));
        });
        document.querySelectorAll("iframe.app-form-frame").forEach((frame) => {
            try { frame.contentWindow?.FuturoTheme?.apply(dark ? "dark" : "light"); } catch { /* same-origin forms only */ }
        });
    };
    window.FuturoTheme = {
        get: () => document.documentElement.dataset.theme === "dark" ? "dark" : "light",
        apply,
        toggle() {
            const theme = this.get() === "dark" ? "light" : "dark";
            try { window.localStorage.setItem(key, theme); } catch { /* preference still works for this document */ }
            apply(theme);
            return theme;
        },
    };
    apply(preferred());
    document.addEventListener("DOMContentLoaded", () => apply(window.FuturoTheme.get()));
    window.addEventListener("storage", (event) => { if (event.key === key || event.key === null) apply(preferred()); });
    media.addEventListener("change", () => { if (!["dark", "light"].includes(read())) apply(preferred()); });
})();

```

## app.js — botón y anuncio

```javascript
    window.FuturoTheme?.apply(window.FuturoTheme.get());
    doc.addEventListener("click", (event) => {
        if (!event.target.closest("[data-theme-toggle]")) return;
        const theme = window.FuturoTheme?.toggle();
        announce(theme === "dark" ? "Modo oscuro activado." : "Modo claro activado.");
    });


```

## app.js — carga del formulario emergente

```javascript
            const theme = doc.documentElement.dataset.theme;
            if (theme === "dark") frameDoc.documentElement.dataset.theme = "dark";
            else delete frameDoc.documentElement.dataset.theme;
            frameWindow.FuturoTheme?.apply(theme === "dark" ? "dark" : "light");

```

## styles.css — tokens oscuros

```css
html[data-theme="dark"] {
    color-scheme: dark;
    --bg: #0b1116; --surface: #121a21; --surface-soft: #18232c;
    --surface-muted: #1f2d38; --surface-hover: #1b2832;
    --ink: #e6edf3; --ink-soft: #b6c4cf; --muted: #8496a5;
    --line: #23313d; --line-strong: #384d5e; --line-button: #2f4252;
    --brand: #56c23b; --brand-strong: #4cb332; --brand-stronger: #3e9827;
    --brand-soft: rgba(86, 194, 59, 0.14); --brand-line: #2d5a24;
    --brand-blue: #3898ec; --brand-blue-strong: #58a6ff; --brand-blue-soft: rgba(56, 152, 236, 0.15);
    --success: #4ac26b; --success-bg: rgba(46, 160, 67, 0.15); --success-line: rgba(46, 160, 67, 0.4);
    --warning: #e3b341; --warning-bg: rgba(187, 128, 9, 0.15); --warning-line: rgba(187, 128, 9, 0.4);
    --danger: #f85149; --danger-strong: #ff6a63; --danger-bg: rgba(248, 81, 73, 0.14); --danger-line: rgba(248, 81, 73, 0.4);
    --info: #58a6ff; --info-bg: rgba(56, 139, 253, 0.15); --info-line: rgba(56, 139, 253, 0.4);
    --neutral: #9198a1; --neutral-bg: #212c36; --focus: #58a6ff;
    --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.2);
}
```

## styles.css — excepciones e impresión

```css
/* Thème: icon state and hard-coded surface exceptions. */
html[data-theme="dark"] .theme-toggle .icon-moon,
html:not([data-theme="dark"]) .theme-toggle .icon-sun { display: none; }
@media screen {
    html[data-theme="dark"] th,
    html[data-theme="dark"] .table-wrap:has(.row-menu) th:last-child { background: var(--surface-soft); color: var(--ink-soft); border-color: var(--line-strong); }
    html[data-theme="dark"] .desktop-titlebar,
    html[data-theme="dark"] .login-brand-panel { background: #0e171d; }
    html[data-theme="dark"] .desktop-window-button.minimize { background: #183021; }
    html[data-theme="dark"] .desktop-window-button.maximize { background: #1c2e3c; }
    html[data-theme="dark"] .desktop-window-button.close { background: #3b2228; }
    html[data-theme="dark"] .desktop-window-button.maximize span { box-shadow: none; }
    html[data-theme="dark"] .empty { background: var(--surface-soft); border-color: var(--line-strong); }
    html[data-theme="dark"] .value-chip { background: var(--brand-blue-soft); border-color: var(--info-line); color: var(--ink); }
    html[data-theme="dark"] .chips-message { color: var(--danger); }
    html[data-theme="dark"] .chip { background: var(--brand-soft); border-color: var(--brand-line); color: var(--ink); }
    html[data-theme="dark"] .chip-remove { background: var(--surface); border-color: var(--line-button); color: var(--ink); }
    html[data-theme="dark"] .chip-remove:hover { background: var(--surface-hover); }
    html[data-theme="dark"] .attendance-employee.is-open .attendance-employee-detail-inner { border-color: var(--line); }
    html[data-theme="dark"] .status.warning, html[data-theme="dark"] .status.open { color: var(--warning); }
    html[data-theme="dark"] :is(input, textarea)::placeholder { color: var(--muted); }
    html[data-theme="dark"] .deleted-row td { border-bottom-color: var(--danger-line); }
    html[data-theme="dark"] :is(.button.primary, .button.primary:hover, .button.danger, .button.danger:hover, .skip-link, .time-option[aria-pressed="true"]) { color: #071009; }
    html[data-theme="dark"] .loading-spinner { border-color: var(--line); border-top-color: var(--brand-strong); }
}

@media print {
    html, html[data-theme="dark"] {
        color-scheme: light;
    --brand: #449d2d;
    --brand-strong: #347b24;
    --brand-stronger: #2c691f;
    --brand-accent: #60c440;
    --brand-soft: #edf8e9;
    --brand-line: #bfe4b2;
    --brand-blue: #1174c5;
    --brand-blue-strong: #0b5fa7;
    --brand-blue-soft: #eaf4fc;
    --bg: #f8fafc;
    --surface: #ffffff;
    --surface-soft: #f8fafc;
    --surface-muted: #eef2ef;
    --surface-hover: #f3f8f1;
    --ink: #24313d;
    --ink-soft: #3d4c47;
    --muted: #5c6c67;
    --line: #e2e8f0;
    --line-strong: #838f89;
    --line-button: #c3cfc8;
    --success: #2f7a1f;
    --success-bg: #edf8e9;
    --success-line: #bfe4b2;
    --warning: #7a4d05;
    --warning-bg: #fff4df;
    --warning-line: #ead29d;
    --danger: #a9271f;
    --danger-strong: #8d211a;
    --danger-bg: #fff0ed;
    --danger-line: #efc1ba;
    --info: #0b5fa7;
    --info-bg: #eaf4fc;
    --info-line: #b9d9f0;
    --neutral: #4d5c57;
    --neutral-bg: #eceeea;
    --focus: #1174c5;
    --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.04);
    --shadow-md: var(--shadow-sm);
    --shadow-menu: var(--shadow-sm);
    --ring: 0 0 0 3px rgba(68, 157, 45, 0.2);
    }
}

```
