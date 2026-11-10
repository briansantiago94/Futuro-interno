"""Pruebas acotadas sin red, sobre archivos creados por esta auditoría."""
import io
import json
import os
import zipfile
from pathlib import Path
import django
django.setup()
from django.test import Client
from django.core.files.uploadedfile import SimpleUploadedFile
from flota.excel_import import read_shared_strings, column_index
from flota.forms import UserPhotoForm
from flota.models import AppUser

root = Path(os.environ['FUTURO_DATA_DIR'])
assert 'futuro-audit-' in str(root)
sample = root / 'media' / 'excel' / 'synthetic-audit.csv'
sample.parent.mkdir(parents=True, exist_ok=True)
sample.write_text('synthetic,value\naudit,1\n', encoding='utf-8')
response = Client().get('/media/excel/synthetic-audit.csv')
response.close()

payload = ('<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>'
           + 'A' * (1024*1024) + '</t></si></sst>').encode()
buffer = io.BytesIO()
with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
    archive.writestr('xl/sharedStrings.xml', payload)
with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
    strings = read_shared_strings(archive)
photo = UserPhotoForm(files={'photo': SimpleUploadedFile('synthetic.jpg', b'not an image',
                      content_type='image/jpeg')}, instance=AppUser(name='synthetic'))
print(json.dumps({'anonymous_media_status_default_debug': response.status_code,
 'zip_bytes': len(buffer.getvalue()), 'decoded_characters': len(strings[0]),
 'out_of_range_column_index_without_allocation': column_index('ZZZZZZ1'),
 'non_image_jpg_accepted': photo.is_valid()}, indent=2))
