"""Transformación de fuentes revisada; no lee bases, registros ni configuración real."""
import ast
from pathlib import Path
import re
import zipfile

root = Path(__file__).resolve().parents[2]
backup = Path(__file__).with_name('fuentes-antes.zip')
if backup.exists():
    raise SystemExit('La transformación ya tiene respaldo; no repetir automáticamente.')
with zipfile.ZipFile(backup, 'w', zipfile.ZIP_DEFLATED) as archive:
    for folder in ('flota', 'porteria', 'desktop/electron', 'desktop/scripts'):
        for path in (root/folder).rglob('*'):
            if path.is_file() and path.suffix in ('.py', '.html', '.css', '.js') and '__pycache__' not in path.parts:
                archive.write(path, path.relative_to(root))

def edit(name, transform):
    path = root/name
    path.write_text(transform(path.read_text(encoding='utf-8')), encoding='utf-8')

def remove_nodes(text, predicate):
    lines = text.splitlines(keepends=True)
    spans = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and predicate(node):
            spans.append((min([node.lineno]+[d.lineno for d in node.decorator_list])-1, node.end_lineno))
    for start, end in sorted(spans, reverse=True):
        del lines[start:end]
    return ''.join(lines)

edit('flota/views.py', lambda s: remove_nodes(s, lambda n: n.name.startswith('ai_')))
edit('flota/views.py', lambda s: re.sub(r'^from \.services\.(?:gemini_analysis|ai_chat|paths) import .*\n', '', s, flags=re.M))
edit('flota/tests.py', lambda s: remove_nodes(s, lambda n: isinstance(n, ast.ClassDef) and n.name.startswith(('Gemini', 'Ai'))))
edit('flota/tests.py', lambda s: re.sub(r'^from \.services\.(?:gemini_analysis|ai_chat) import .*\n', '', s, flags=re.M))
edit('flota/test_audit_security.py', lambda s: remove_nodes(s, lambda n: n.name in {
    'chat', 'test_analysis_permission_does_not_grant_attendance_data', 'test_allowed_area_still_starts_job',
    'test_general_requires_all_areas', 'test_legacy_operator_cannot_read_all_data_via_ai',
    'test_analysis_user_cannot_update_shared_keys', 'test_malformed_json_returns_400'}))
edit('flota/test_audit_security.py', lambda s: s.replace("permissions=['analysis.use']", "permissions=[]"))
edit('flota/test_limpieza.py', lambda s: remove_nodes(s, lambda n: n.name == 'test_ai_chat_rejects_impossible_dates'))
edit('flota/test_web_security.py', lambda s: remove_nodes(s, lambda n: n.name == 'test_ai_disabled_on_web').replace('AI_ENABLED=False, ', ''))
edit('flota/test_ux_catalogos.py', lambda s: s.replace(', "ai_analysis"', ''))
edit('flota/urls.py', lambda s: ''.join(line for line in s.splitlines(keepends=True) if 'views.ai_' not in line))
edit('flota/permissions.py', lambda s: ''.join(line for line in s.splitlines(keepends=True) if 'analysis.use' not in line))
edit('flota/middleware.py', lambda s: s.replace(', "ai_chat_start", "ai_chat_status", "ai_chat_cancel"', ''))
for name in ('porteria/settings.py', 'porteria/settings_web.py'):
    edit(name, lambda s: ''.join(line for line in s.splitlines(keepends=True) if not line.startswith('AI_ENABLED =')))
edit('flota/permission_context.py', lambda s: s.replace(", 'ai_enabled': settings.AI_ENABLED", ''))
edit('flota/templates/flota/base.html', lambda s: re.sub(r'\s*{% if ai_enabled %}.*?{% endif %}', '', s, count=1, flags=re.S))
edit('flota/static/flota/styles.css', lambda s: re.sub(r'/\* 5\.3 Asistente IA \*/.*?(?=/\* 6\. Movimiento)', '', s, flags=re.S))
edit('flota/static/flota/styles.css', lambda s: ''.join(line for line in s.splitlines(keepends=True) if '.ai-' not in line and '@keyframes ai-thinking' not in line))
edit('README.md', lambda s: s.replace('parámetros locales, incluidas las claves de Gemini y Groq.', 'parámetros locales de la aplicación.'))
for name in ('flota/services/ai_chat.py', 'flota/services/gemini_analysis.py', 'flota/templates/flota/ai_analysis.html'):
    target = (root/name).resolve()
    assert target.is_relative_to(root)
    target.unlink()
print('IA retirada de fuentes, rutas, interfaz y pruebas obsoletas. Respaldo de fuentes conservado.')
