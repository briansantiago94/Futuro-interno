"""Build the independent package from compiled, pinned sources; no personal data."""
from pathlib import Path
import hashlib
import json
import shutil
import sys
import zipfile

repo = Path(__file__).resolve().parent.parent
native = Path(sys.argv[1]).resolve()
bundle = Path(sys.argv[2]).resolve()
output = Path(sys.argv[3]).resolve()
output.mkdir(parents=True, exist_ok=True)
package = output / 'Archivo-local-Santiago'
shutil.copytree(bundle, package / 'programa')
zapfast = package / 'programa/ZapFast-Futuro'; zapfast.mkdir()
for name in ('zapfast.exe',):
    shutil.copy2(native / 'target/release' / name, zapfast / name)
for name in ('LICENSE', 'THIRD-PARTY-NOTICES.md'):
    shutil.copy2(native / name, zapfast / name)
runtime = Path('C:/Windows/System32/vcruntime140.dll')
if not runtime.is_file(): raise RuntimeError('Microsoft VC Runtime requerido')
shutil.copy2(runtime, zapfast / runtime.name)
digest = hashlib.sha256((zapfast/'zapfast.exe').read_bytes()).hexdigest()
(zapfast/'Futuro-edition.json').write_text(json.dumps({'edition':'Futuro-Archivo','sha256':digest,'upstream':'4497f08cee368235dedb4848990916bb40bfc88e'}))
for name in ('Instalar.cmd','instalar.ps1','LEEME.txt'):
    shutil.copy2(repo/'archivo_pc'/name,package/name)
shutil.copytree(repo/'archivo_pc',package/'fuentes/archivo_pc',ignore=shutil.ignore_patterns('__pycache__'))
shutil.copytree(repo/'integrations/zapfast',package/'fuentes/zapfast-adaptacion',ignore=shutil.ignore_patterns('__pycache__'))
with zipfile.ZipFile(package/'fuentes/zapfast-source.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
    for path in native.rglob('*'):
        relative=path.relative_to(native)
        if path.is_file() and not any(p in {'.git','target'} for p in relative.parts): z.write(path,relative)
with zipfile.ZipFile(output/'Archivo-local-Santiago-Prueba.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
    for path in package.rglob('*'):
        if path.is_file():z.write(path,path.relative_to(package))
archive=output/'Archivo-local-Santiago-Prueba.zip'
archive.with_suffix('.zip.sha256').write_text(hashlib.sha256(archive.read_bytes()).hexdigest()+'  '+archive.name+'\n')
print('Paquete aislado generado; sin sesiones, credenciales ni mensajes reales.')
