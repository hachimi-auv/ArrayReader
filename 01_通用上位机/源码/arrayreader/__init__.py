"""Array Reader host application core package.

Pure-Python transport / protocol / session / recording / firmware services, plus
PySide6 user interface.  The application never performs real hardware writes.
"""
from .version import APP_NAME, APP_VERSION, APP_BUILD, PROTOCOL_VERSION, ORGANIZATION

__all__ = ["APP_NAME", "APP_VERSION", "APP_BUILD", "PROTOCOL_VERSION", "ORGANIZATION"]
