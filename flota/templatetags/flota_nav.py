"""Marca en el servidor el enlace y el módulo actuales del menú lateral.

Antes lo hacía sólo app.js después de pintar la página: durante un cuadro el
menú aparecía sin resaltar y después se marcaba (se veía como un parpadeo al
pasar de una pantalla a otra). La regla es la misma que linkScore en app.js, que
sigue corriendo y llega al mismo resultado.
"""
import html
import re
from urllib.parse import parse_qs, urlsplit

from django import template
from django.utils.safestring import mark_safe

register = template.Library()

LINK_RE = re.compile(r'<a\b[^>]*\bclass="[^"]*\bnav-link\b[^"]*"[^>]*>')
ATTR_RE = lambda name: re.compile(r'\b' + name + r'="([^"]*)"')  # noqa: E731
HREF_RE = ATTR_RE("href")
MATCH_RE = ATTR_RE("data-nav-match")
DETAILS_RE = re.compile(r"(<details\b[^>]*>)(.*?)(</details>)", re.S)


def _section(query):
    return (parse_qs(query).get("section") or [None])[0]


def link_score(tag, path, section):
    href = HREF_RE.search(tag)
    if not href:
        return 0
    target = urlsplit(html.unescape(href.group(1)))
    if target.scheme or target.netloc:
        return 0
    match = MATCH_RE.search(tag)
    prefixes = [target.path] + (html.unescape(match.group(1)).split() if match else [])
    matched = max([0] + [len(p) for p in prefixes if (path == "/" if p == "/" else path.startswith(p))])
    if not matched or _section(target.query) != section:
        return 0
    return matched + (100 if _section(target.query) else 0)


def mark_current(rendered, path, section):
    tags = list(LINK_RE.finditer(rendered))
    scores = [link_score(m.group(0), path, section) for m in tags]
    best = max([0] + scores)
    if not best:
        return rendered
    out, last = [], 0
    for m, score in zip(tags, scores):
        out.append(rendered[last:m.start()])
        tag = m.group(0)
        if score == best and "aria-current" not in tag:
            tag = tag[:-1] + ' aria-current="page">'
        out.append(tag)
        last = m.end()
    out.append(rendered[last:])
    marked = "".join(out)

    def module(block):
        opening, body, closing = block.groups()
        if 'aria-current="page"' in body:
            body = re.sub(r'class="module-heading(?! is-current)', 'class="module-heading is-current', body, count=1)
        return opening + body + closing

    return DETAILS_RE.sub(module, marked)


class NavCurrentNode(template.Node):
    def __init__(self, nodelist):
        self.nodelist = nodelist

    def render(self, context):
        rendered = self.nodelist.render(context)
        request = context.get("request")
        if request is None:
            return rendered
        return mark_safe(mark_current(rendered, request.path, request.GET.get("section")))


@register.tag
def navcurrent(parser, token):
    nodelist = parser.parse(("endnavcurrent",))
    parser.delete_first_token()
    return NavCurrentNode(nodelist)
