"""Interface language switching and translation resources.

Maintained with ``tools/translations.py`` (extract / fill / release);
runtime API is re-exported from ``manager``.
"""

from .manager import (
    CODES,
    TRANSLATION_DIR,
    activate,
    bind,
    current,
    plural,
    resolve,
    retranslate,
    stored_pref,
)

__all__ = [
    "CODES",
    "TRANSLATION_DIR",
    "activate",
    "bind",
    "current",
    "plural",
    "resolve",
    "retranslate",
    "stored_pref",
]
