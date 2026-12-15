"""Íconos de la app: SVG en línea, a dos tonos, sin archivos externos.

Cada parte del dibujo lleva una clase que styles.css pinta:
  s  relleno suave del color del texto
  w  relleno del color de la superficie (ruedas, ventanas sobre el cuerpo)
  a  detalle de acento (azul de la marca)
  al acento solo en el trazo
Así funcionan igual en modo claro, oscuro y sobre fondos de color.
"""

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()

ICONS = {
    # Vehículos
    "camion": (
        '<rect class="s" x="1.5" y="5" width="13" height="10" rx="1.2"/>'
        '<path class="s" d="M14.5 8h4.2l3 3.6V15h-7.2z"/>'
        '<path class="a" d="M16.2 9.6h2l1.6 2h-3.6z"/>'
        '<path d="M1.5 15h20.2"/>'
        '<circle class="w" cx="5.5" cy="17.2" r="2.2"/><circle class="w" cx="17.6" cy="17.2" r="2.2"/>'
    ),
    "camioneta": (
        '<path class="s" d="M1.5 15.5V12h9.5V8.5h5.2l3.3 3.5h3v3.5z"/>'
        '<path class="a" d="M12.6 10h3l1.7 2h-4.7z"/>'
        '<circle class="w" cx="6" cy="16.5" r="2.2"/><circle class="w" cx="17.5" cy="16.5" r="2.2"/>'
    ),
    "auto": (
        '<path class="s" d="M2 15.5V12.5l2.8-4.5h9.6l3.6 4.5h3.5v3z"/>'
        '<path class="a" d="M6 9.6h3.6v2.6H4.6zM11.2 9.6h2.6l2 2.6h-4.6z"/>'
        '<circle class="w" cx="6.5" cy="16.3" r="2.2"/><circle class="w" cx="16.8" cy="16.3" r="2.2"/>'
    ),
    "maquina": (
        '<rect class="s" x="2" y="9.5" width="10" height="5.5" rx="1"/>'
        '<path class="s" d="M4 9.5V5.5h4.8l1.7 4"/>'
        '<path d="M12 11.5l5-6.2 3.6 2.6"/>'
        '<path class="a" d="M20.6 7.9l1.2 4.3-3.6.4z"/>'
        '<rect class="s" x="1.5" y="15.5" width="11.5" height="4.2" rx="2.1"/>'
        '<circle cx="4.4" cy="17.6" r=".9"/><circle cx="10.1" cy="17.6" r=".9"/>'
    ),
    "moto": (
        '<path class="s" d="M8 13h6.5l2-3.2h2.8"/>'
        '<path class="al" d="M9.2 10.2h4.2"/>'
        '<path d="M16.6 9.8l2.6 6.2M8 13l-3 3"/>'
        '<circle class="w" cx="5" cy="16" r="3.2"/><circle class="w" cx="19.2" cy="16" r="3.2"/>'
    ),
    "externo": (
        '<path class="s" d="M2 15.5V12.5l2.8-4.5h9.6l3.6 4.5h3.5v3z"/>'
        '<path class="a" d="M6 9.6h3.6v2.6H4.6zM11.2 9.6h2.6l2 2.6h-4.6z"/>'
        '<circle class="w" cx="6.5" cy="16.3" r="2.2"/><circle class="w" cx="16.8" cy="16.3" r="2.2"/>'
    ),
    # Menú y secciones
    "porteria": (
        '<rect class="s" x="3" y="6" width="4" height="15" rx="1"/>'
        '<rect class="s" x="7" y="8.5" width="14.5" height="3.6" rx="1.8"/>'
        '<path class="al" d="M10.5 8.5l-2 3.6M14.5 8.5l-2 3.6M18.5 8.5l-2 3.6"/>'
        '<path d="M2 21h7"/>'
    ),
    "recepcion": (
        '<path class="s" d="M3 21V9.5l9-5.5 9 5.5V21z"/>'
        '<rect class="w" x="7" y="13" width="4" height="4" rx=".5"/>'
        '<rect class="w" x="13" y="13" width="4" height="4" rx=".5"/>'
        '<rect class="a" x="10" y="17" width="4" height="4" rx=".5"/>'
    ),
    "personal": (
        '<rect class="s" x="3" y="4" width="18" height="16" rx="2"/>'
        '<circle class="w" cx="9" cy="10" r="2.4"/>'
        '<path d="M5.6 16.5c.6-2 1.8-3 3.4-3s2.8 1 3.4 3"/>'
        '<circle class="w" cx="17" cy="13" r="3"/><path class="al" d="M17 11.6V13l1 .8"/>'
    ),
    # Contenedor (volquete) con carga: el viaje llevó o trajo basura.
    "basura": (
        '<path class="s" d="M2.5 9.5h19l-2.2 9H4.7z"/>'
        '<path class="a" d="M5.5 9.5c.4-1.8 1.9-2.8 3.4-2.4.8-1.7 2.8-2.4 4.3-1.3 1.4-.8 3.3-.1 3.8 1.5 1.3 0 2.4.9 2.6 2.2z"/>'
        '<path d="M8.5 12v4M12 12v4M15.5 12v4"/>'
        '<circle class="w" cx="7.5" cy="19.6" r="1.6"/><circle class="w" cx="16.5" cy="19.6" r="1.6"/>'
    ),
    "peaje": (
        '<path class="s" d="M3.5 21V10h7v11z"/>'
        '<path class="a" d="M2 10h10l-1.6-4.5H3.6z"/>'
        '<path d="M5.5 13h3v3h-3z"/>'
        '<rect class="s" x="10.5" y="13" width="11" height="2.6" rx="1.3"/>'
        '<path class="al" d="M14 13l-1.3 2.6M17.5 13l-1.3 2.6"/>'
        '<path d="M2 21h20"/>'
    ),
    "editar": (
        '<path class="s" d="M14.6 5.4l4 4L8.8 19.2 4.5 19.5l.3-4.3z"/>'
        '<path class="a" d="M14.6 5.4l1.7-1.7a1.4 1.4 0 0 1 2 0l2 2a1.4 1.4 0 0 1 0 2l-1.7 1.7z"/>'
        '<path d="M6.3 15.2l2.5 2.5"/>'
        '<path class="al" d="M13 20.5h7"/>'
    ),
    # Acciones de menús y botones
    "eliminar": (
        '<path class="s" d="M5.5 7.5h13l-1.1 12.2a1.6 1.6 0 0 1-1.6 1.5H8.2a1.6 1.6 0 0 1-1.6-1.5z"/>'
        '<path d="M3.5 7.5h17"/>'
        '<path class="a" d="M9.5 7.5V5.2c0-.7.5-1.2 1.2-1.2h2.6c.7 0 1.2.5 1.2 1.2v2.3"/>'
        '<path class="al" d="M10 11.5v6M14 11.5v6"/>'
    ),
    "entrada": (
        '<path class="s" d="M13 3.5h5.5a1.5 1.5 0 0 1 1.5 1.5v14a1.5 1.5 0 0 1-1.5 1.5H13z"/>'
        '<path class="al" d="M3.5 12h11M11 8l4 4-4 4"/>'
    ),
    "salida": (
        '<path class="s" d="M4 3.5h5.5v17H4A1.5 1.5 0 0 1 2.5 19V5A1.5 1.5 0 0 1 4 3.5z"/>'
        '<path class="al" d="M9 12h11.5M17 8l4 4-4 4"/>'
    ),
    "ver": (
        '<path class="s" d="M1.8 12S5.5 5.5 12 5.5 22.2 12 22.2 12 18.5 18.5 12 18.5 1.8 12 1.8 12z"/>'
        '<circle class="a" cx="12" cy="12" r="3.2"/>'
    ),
    "restaurar": (
        '<circle class="s" cx="12.5" cy="12" r="7.5"/>'
        '<path d="M5 12a7.5 7.5 0 1 0 2.2-5.3L4.5 9.3"/>'
        '<path class="al" d="M4.5 5v4.3h4.3"/>'
        '<path class="al" d="M12.5 8.5V12l2.5 1.6"/>'
    ),
    "descargar": (
        '<path class="s" d="M3.5 15.5v3a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-3z"/>'
        '<path class="al" d="M12 3.5v11M7.5 10l4.5 4.5 4.5-4.5"/>'
    ),
    "clave": (
        '<circle class="s" cx="8" cy="12" r="4.5"/>'
        '<circle class="w" cx="7" cy="12" r="1.4"/>'
        '<path class="al" d="M12.5 12h9M18.5 12v3M21.5 12v2.2"/>'
    ),
    "etiqueta": (
        '<path class="s" d="M3 4.5v6.3l9.7 9.7 7.8-7.8L10.8 3H4.5A1.5 1.5 0 0 0 3 4.5z"/>'
        '<circle class="a" cx="7.5" cy="7.5" r="1.6"/>'
    ),
    "reporte": (
        '<rect class="s" x="4" y="3" width="16" height="18" rx="2"/>'
        '<path class="al" d="M8 16.5v-3M12 16.5v-7M16 16.5v-5"/>'
    ),
    "enviar": (
        '<path class="s" d="M3 11.5 21 3.5l-6.5 17-3.2-6.6z"/>'
        '<path class="al" d="M11.3 13.9 21 3.5"/>'
    ),
    "quitar": (
        '<circle class="s" cx="12" cy="12" r="9"/>'
        '<path class="al" d="M8.5 8.5l7 7M15.5 8.5l-7 7"/>'
    ),
    "campana": (
        '<path class="s" d="M6.5 9.5a5.5 5.5 0 0 1 11 0c0 5.5 2.5 7 2.5 7H4s2.5-1.5 2.5-7Z"/>'
        '<path class="al" d="M10 20a2.2 2.2 0 0 0 4 0"/>'
    ),
    "configuracion": (
        '<path class="s" d="M12 2.8l2 1.8 2.6-.4 1 2.5 2.4 1.2-.5 2.6 1.5 2.2-1.9 1.9.1 2.6-2.6.6-1.3 2.3-2.5-.9L12 21.2l-1.8-1.9-2.5.9-1.3-2.3-2.6-.6.1-2.6L2 12.7l1.5-2.2-.5-2.6 2.4-1.2 1-2.5 2.6.4z"/>'
        '<circle class="a" cx="12" cy="12" r="3.2"/>'
    ),
}

VEHICLE_ICON_LABELS = {
    "camion": "Camión",
    "camioneta": "Camioneta",
    "auto": "Auto",
    "maquina": "Máquina",
    "moto": "Moto",
}


def icon_svg(name, label="", css=""):
    paths = mark_safe(ICONS.get(name) or ICONS["externo"])
    classes = f"ico {css}".strip()
    if label:
        return format_html('<svg class="{}" viewBox="0 0 24 24" role="img" aria-label="{}">{}</svg>', classes, label, paths)
    return format_html('<svg class="{}" viewBox="0 0 24 24" aria-hidden="true">{}</svg>', classes, paths)


@register.simple_tag
def icon(name, label="", css=""):
    """{% icon "porteria" %}: un ícono del set (decorativo si no tiene label)."""
    return icon_svg(name, label, css)


ACTION_ICONS = ("editar", "eliminar", "entrada", "salida", "ver", "restaurar", "descargar",
                "clave", "etiqueta", "reporte", "enviar", "quitar", "peaje")


@register.simple_tag
def action_icons():
    """Plantilla oculta con los íconos que app.js pone en los botones de acción."""
    items = "".join(f'<span data-icon="{name}">{icon_svg(name)}</span>' for name in ACTION_ICONS)
    return mark_safe(f'<template id="action-icons">{items}</template>')


@register.simple_tag
def vehicle_icon(kind, external=False):
    """Recuadro con el dibujo del tipo de vehículo; externo = azul."""
    label = VEHICLE_ICON_LABELS.get(kind or "", "Externo" if external else "Vehículo")
    css = "vehicle-icon is-external" if external else "vehicle-icon"
    return format_html('<span class="{}" title="{}">{}</span>', css, label, icon_svg(kind or "externo", label))
