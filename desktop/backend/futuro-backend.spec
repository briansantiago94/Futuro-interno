# -*- mode: python ; coding: utf-8 -*-
# Motor local de escritorio en modo carpeta (arranca más rápido que un único ejecutable).
# Se compila en cada sistema con: npm run build:backend (desde desktop/).
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules


BACKEND_DIR = Path(SPECPATH).resolve()
PROJECT_ROOT = BACKEND_DIR.parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


def is_test_module(name):
    return any(part == "tests" or part.startswith("test_") for part in name.split("."))


def project_files(source, target):
    """Archivos de datos sin copias históricas ni archivos ocultos del sistema."""
    for file in sorted(source.rglob("*")):
        if file.is_file() and not file.name.startswith(".") and ".backup_antes_" not in file.name:
            yield str(file), (Path(target) / file.parent.relative_to(source)).as_posix()


project_modules = collect_submodules("flota") + collect_submodules("porteria")
hiddenimports = [name for name in project_modules if not is_test_module(name)]
reportlab_datas, reportlab_binaries, reportlab_hiddenimports = collect_all("reportlab")
hiddenimports += reportlab_hiddenimports

datas = list(project_files(PROJECT_ROOT / "flota" / "templates", "flota/templates"))
# Los PDF buscan el logo con los buscadores de estáticos de Django.
datas.append((str(PROJECT_ROOT / "flota" / "static" / "flota" / "brand-logo.png"), "flota/static/flota"))
datas += reportlab_datas


a = Analysis(
    [str(BACKEND_DIR / "desktop_wsgi.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=reportlab_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[name for name in project_modules if is_test_module(name)] + ["tkinter", "_tkinter", "waitress", "whitenoise", "pyotp"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    # PyInstaller agrega .exe en Windows.
    name="futuro-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="futuro-backend",
)
