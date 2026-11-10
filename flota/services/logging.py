import logging
from django.conf import settings
import os
from pathlib import Path
from logging.handlers import RotatingFileHandler

from .paths import load_local_settings, logs_dir


def get_logger():
    logger = logging.getLogger("futuro_construcciones")
    if logger.handlers:
        return logger
    if getattr(settings, "CLOUD_MODE", False):
        logger.addHandler(logging.StreamHandler())
        logger.setLevel(logging.INFO)
        return logger
    config = load_local_settings()
    handler = RotatingFileHandler(
        logs_dir() / (f"{Path(config["log_file"]).stem}-{os.getpid()}.log" if os.environ.get("FUTURO_SHARED_DATA") == "1" else config["log_file"]), encoding="utf-8", maxBytes=2_000_000, backupCount=3
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger
