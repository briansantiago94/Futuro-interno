import re
import zipfile
from pathlib import Path
from django.conf import settings
from django.core.exceptions import ValidationError
from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError

MAX_XML_BYTES = 8 * 1024 * 1024
MAX_ZIP_BYTES = 40 * 1024 * 1024
MAX_COLUMNS = 256
MAX_ROWS = 50000
MAX_CELLS = 200000


def validate_archive(archive):
    items = archive.infolist()
    if len(items) > 1000 or sum(item.file_size for item in items) > MAX_ZIP_BYTES:
        raise ValueError('El Excel supera el límite de contenido descomprimido.')
    if len({item.filename for item in items}) != len(items):
        raise ValueError('El Excel contiene nombres duplicados.')
    for item in items:
        if (item.flag_bits & 1 or item.file_size > MAX_XML_BYTES or
                item.file_size > max(item.compress_size, 1) * 100 or
                item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError('El Excel contiene una entrada demasiado grande, comprimida o incompatible.')


def read_xml(archive, name):
    validate_archive(archive)
    with archive.open(name) as source:
        data = source.read(MAX_XML_BYTES + 1)
    if len(data) > MAX_XML_BYTES:
        raise ValueError('El contenido XML es demasiado grande.')
    try:
        root = fromstring(data, forbid_dtd=True)
        nodes = 0
        for node in root.iter():
            nodes += 1
            if nodes > MAX_CELLS or len(node.text or '') > 32767 or any(len(value) > 4096 for value in node.attrib.values()):
                raise ValueError('El XML supera los límites de celdas o texto.')
        return root
    except (DefusedXmlException, ParseError) as error:
        raise ValueError('El XML contiene declaraciones no permitidas.') from error


def column_index(reference):
    match = re.fullmatch(r'([A-Za-z]{1,3})([0-9]{0,7})', reference)
    if not match:
        raise ValueError('Referencia de columna inválida.')
    index = 0
    for character in match.group(1).upper():
        index = index * 26 + ord(character) - ord('A') + 1
    if index > MAX_COLUMNS:
        raise ValueError('La planilla supera el límite de 256 columnas.')
    return index - 1


def validate_upload(upload):
    if upload.size > settings.MAX_UPLOAD_BYTES:
        raise ValidationError('Cada archivo debe ocupar como máximo 10 MB.')
    return upload
