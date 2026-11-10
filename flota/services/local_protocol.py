"""Adaptación segura entre el origen privado de Electron y el WSGI local."""


ELECTRON_ORIGIN = "futuro://app"
WSGI_ORIGIN = "http://app.local"


def normalize_desktop_header(header_name, value):
    """Conserva CSRF activo haciendo equivalentes los dos orígenes locales."""
    key = header_name.upper().replace("-", "_")
    if key == "ORIGIN" and value.rstrip("/") == ELECTRON_ORIGIN:
        return WSGI_ORIGIN
    if key == "REFERER" and value.startswith(ELECTRON_ORIGIN):
        suffix = value[len(ELECTRON_ORIGIN):]
        return f"{WSGI_ORIGIN}{suffix or '/'}"
    return value
