"""Arma el ZIP del fichador (agente + archivo de WhatsApp + ZapFast Futuro). Sin datos personales.

Uso: python fichador_pc/empaquetar.py <FuturoFichador.exe> <zapfast-source compilado> <salida>
"""
from pathlib import Path
import hashlib
import json
import shutil
import sys
import zipfile

UPSTREAM = '4497f08cee368235dedb4848990916bb40bfc88e'
SCRIPTS = ('Instalar.cmd', 'instalar.ps1', 'supervisor.ps1', 'indicador.ps1', 'indicador.vbs',
           'whatsapp_settings.ps1', 'config.json', 'LEEME.md')


def build(exe, native, output, runtime=Path('C:/Windows/System32/vcruntime140.dll')):
    here = Path(__file__).resolve().parent
    package = output / 'Futuro-Fichador'
    if package.exists():
        shutil.rmtree(package)
    zapfast = package / 'ZapFast-Futuro'
    zapfast.mkdir(parents=True)
    shutil.copy2(exe, package / 'FuturoFichador.exe')
    for name in SCRIPTS:
        shutil.copy2(here / name, package / name)
    shutil.copy2(native / 'target/release/zapfast.exe', zapfast / 'zapfast.exe')
    for name in ('LICENSE', 'THIRD-PARTY-NOTICES.md'):
        shutil.copy2(native / name, zapfast / name)
    shutil.copy2(native / 'packaging/zapfast-portable.txt', zapfast / 'zapfast-portable.txt')
    if not runtime.is_file():
        raise RuntimeError('Falta Microsoft VC Runtime (vcruntime140.dll)')
    shutil.copy2(runtime, zapfast / 'vcruntime140.dll')
    digest = hashlib.sha256((zapfast / 'zapfast.exe').read_bytes()).hexdigest()
    (zapfast / 'Futuro-edition.json').write_text(json.dumps(
        {'edition': 'Futuro', 'sha256': digest, 'upstream': UPSTREAM, 'archivo': True}), encoding='utf-8')
    archive = output / 'Futuro-Fichador.zip'
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(package.rglob('*')):
            if path.is_file():
                bundle.write(path, path.relative_to(package))
    archive.with_suffix('.zip.sha256').write_text(
        hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name + '\n', encoding='utf-8')
    return archive


if __name__ == '__main__':
    exe, native, output = (Path(arg).resolve() for arg in sys.argv[1:4])
    output.mkdir(parents=True, exist_ok=True)
    print('Paquete generado:', build(exe, native, output))
