"""Aísla las pruebas de los datos reales.

Archivos subidos, configuración, respaldos y registros van a una carpeta temporal
propia de cada corrida, que se borra al terminar. Los módulos de pruebas lo importan
para que también rija al correr uno solo.
"""
import atexit
import logging
import os
import shutil
import tempfile
from pathlib import Path

from django.test.utils import override_settings


def _close_log_handlers():
    logger = logging.getLogger("futuro_construcciones")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


def _isolate():
    root = Path(tempfile.mkdtemp(prefix="futuro-pruebas-"))
    os.environ["FUTURO_DATA_DIR"] = str(root)
    override_settings(MEDIA_ROOT=str(root / "media")).enable()
    # Un registro abierto antes de aislar seguiría escribiendo en la carpeta real.
    _close_log_handlers()

    def cleanup():
        _close_log_handlers()
        shutil.rmtree(root, ignore_errors=True)

    atexit.register(cleanup)
    return root


TEST_DATA_DIR = _isolate()
