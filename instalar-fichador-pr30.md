Estás en la PC de la garita (Windows), en el clon local del repo Futuro-interno. Instalá en esta PC la última versión del agente del fichador, con el arreglo de seguridad del PR https://github.com/briansantiago94/Futuro-interno/pull/30 (commit f289074 en la rama `codex/fichador-zapfast-main`). Al 2026-12-09 el PR seguía abierto y sin mergear (verificado); si ya está mergeado, usá `main`.

El arreglo: `fichador_pc/whatsapp_runtime.py` ahora abre ZapFast siempre desde `C:\ProgramData\FuturoFichador\app\ZapFast-Futuro\zapfast.exe` y no desde `whatsapp\config.json` (que cualquier usuario puede editar). Solo cambia FuturoFichador.exe; zapfast.exe no cambia.

Pasos:

1. `git fetch` y checkout de `main` (si #30 está mergeado) o de `codex/fichador-zapfast-main`. Correr `python -m unittest discover -s fichador_pc -p "test_*.py"` y confirmar que pasa. En Linux pasaron 42 tests con 5 salteados (probablemente solo de Windows); acá tienen que correr.
2. Recompilar FuturoFichador.exe sin consola, igual que la instalación del 2026-12-09: Python 3.12, PyInstaller 6.22.0, pyzk 0.9, tzdata. Ver `fichador_pc/requirements-build.txt` y `fichador_pc/LEEME.md`.
3. Armar la carpeta del paquete con el exe nuevo y los scripts de `fichador_pc`. Reutilizar los archivos de ZapFast-Futuro (zapfast.exe, vcruntime140.dll, Futuro-edition.json, licencias) del paquete o la instalación actual, sin modificarlos.
4. Ejecutar el instalador como administrador (Instalar.cmd / instalar.ps1). Conserva la cola, la clave, la Comm Key y la configuración.
5. Verificar: el agente lee el reloj sin errores, `security_warning` está vacío, no hay pendientes atascados, y el `whatsapp_runtime.py` empaquetado es la versión nueva (buscar la ruta fija `app\ZapFast-Futuro\zapfast.exe`).
6. Resumir qué quedó instalado (versión/fecha del exe) y si algo falló.

No imprimas ni copies la Comm Key ni la clave web.
