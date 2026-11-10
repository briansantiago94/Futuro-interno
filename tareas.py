#!/usr/bin/env python3
"""Tareas del proyecto en Windows, macOS y Linux.

Uso: python tareas.py <preparar|escritorio|instalador|pruebas> [opciones]
(en macOS y Linux el comando puede llamarse python3).
"""
import argparse
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
VENV = RAIZ / ".venv"
DESKTOP = RAIZ / "desktop"
WINDOWS = os.name == "nt"


def salir(mensaje):
    print(f"\n{mensaje}\n", file=sys.stderr)
    sys.exit(1)


def python_del_proyecto():
    return VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")


def entorno_funciona(python):
    try:
        return subprocess.run([str(python), "-c", "pass"], capture_output=True).returncode == 0
    except OSError:
        return False


def exigir_entorno():
    if not python_del_proyecto().exists():
        salir("Falta el entorno del proyecto: ejecutá primero  python tareas.py preparar")


def npm():
    # En Windows npm es npm.cmd: shutil.which lo encuentra con su extensión.
    ejecutable = shutil.which("npm")
    if not ejecutable:
        salir("No se encontró npm. Instalá Node.js LTS desde https://nodejs.org y volvé a intentar.")
    return ejecutable


def entorno_electron(**extra):
    env = dict(os.environ, **extra)
    # Algunos editores la definen y hace que Electron corra como Node, sin ventana.
    env.pop("ELECTRON_RUN_AS_NODE", None)
    return env


def ejecutar(comando, cwd=RAIZ, env=None):
    print("→", " ".join(str(parte) for parte in comando), flush=True)
    resultado = subprocess.run([str(parte) for parte in comando], cwd=cwd, env=env)
    if resultado.returncode != 0:
        sys.exit(resultado.returncode)


def preparar(_args):
    python = python_del_proyecto()
    if not entorno_funciona(python):
        # El entorno se crea con el Python que ejecuta este script.
        if sys.version_info < (3, 10):
            salir(f"Hace falta Python 3.12 para crear el entorno (se detectó {sys.version.split()[0]}).")
        if sys.version_info[:2] != (3, 12):
            print(f"Aviso: el proyecto se prueba con Python 3.12 y este es {sys.version.split()[0]}.")
        # Un .venv copiado de otro equipo o sistema no sirve: se vuelve a crear.
        print(f"Creando el entorno en {VENV}")
        venv.EnvBuilder(with_pip=True, clear=VENV.exists()).create(VENV)
    ejecutar([python, "-m", "pip", "install", "--disable-pip-version-check", "-r", RAIZ / "requirements.txt"])
    ejecutar([npm(), "ci", "--no-audit", "--no-fund"], cwd=DESKTOP, env=entorno_electron())
    print("\nListo. Probá con: python tareas.py escritorio")


def escritorio(_args):
    exigir_entorno()
    if not (DESKTOP / "node_modules").exists():
        salir("Faltan las dependencias de escritorio: ejecutá primero  python tareas.py preparar")
    ejecutar([npm(), "start"], cwd=DESKTOP, env=entorno_electron())


def instalador(_args):
    exigir_entorno()
    python = python_del_proyecto()
    ejecutar([python, "-m", "pip", "install", "--disable-pip-version-check", "-r", RAIZ / "requirements-build.txt"])
    if not (DESKTOP / "node_modules").exists():
        ejecutar([npm(), "ci", "--no-audit", "--no-fund"], cwd=DESKTOP, env=entorno_electron())
    # Proyecto personal: el instalador no se firma salvo que se configure un certificado.
    env = entorno_electron()
    env.setdefault("CSC_IDENTITY_AUTO_DISCOVERY", "false")
    ejecutar([npm(), "run", "dist"], cwd=DESKTOP, env=env)
    print(f"\nInstalador generado en {DESKTOP / 'release'}")


def pruebas(args):
    exigir_entorno()
    ejecutar([python_del_proyecto(), "manage.py", "test", *(args.etiquetas or ["flota"]), "--noinput"])


def main():
    parser = argparse.ArgumentParser(prog="tareas.py", description="Tareas de Futuro Construcciones.")
    subcomandos = parser.add_subparsers(dest="tarea", required=True, metavar="tarea")
    subcomandos.add_parser("preparar", help="crea el .venv, instala requirements y las dependencias de escritorio").set_defaults(funcion=preparar)
    subcomandos.add_parser("escritorio", help="abre la app de escritorio en modo desarrollo").set_defaults(funcion=escritorio)
    subcomandos.add_parser("instalador", help="genera el instalador para este sistema").set_defaults(funcion=instalador)
    comando_pruebas = subcomandos.add_parser("pruebas", help="corre las pruebas de Django")
    comando_pruebas.add_argument("etiquetas", nargs="*", help="pruebas puntuales (por defecto, flota)")
    comando_pruebas.set_defaults(funcion=pruebas)
    args = parser.parse_args()
    try:
        args.funcion(args)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
