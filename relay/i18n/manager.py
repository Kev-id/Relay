"""Interface language management: Qt's native translation pipeline.

English is the source language (the ``tr()`` literals in code); Simplified
Chinese ships as a compiled ``relay_zh_CN.qm`` translation.

Conventions:
- Static texts in long-lived widgets use ``self.tr("...")`` and implement
  ``retranslate()`` so a language switch can refresh them.
- Dynamic texts use ``QCoreApplication.translate("Context", "Template {}").format(...)``.
- Counted texts use ``i18n.plural("Context", "%n file(s)", n)``; Qt's plural
  machinery resolves ``%n`` and this helper backfills the number.
- Translation sources live in ``relay/i18n/translations`` and are maintained
  with ``tools/translations.py`` (extract / fill / release).

User input, session content, AI output, file paths, model IDs and internal
state enums are never translated. Enums only map to display labels at the
presentation layer; stored values stay stable.
"""

from __future__ import annotations

import weakref

from PySide6.QtCore import QCoreApplication, QLocale, QTranslator
from shiboken6 import isValid

from .. import ASSETS, config

TRANSLATION_DIR = ASSETS / "i18n" / "translations"
CODES = config.LANGUAGE_CODES
# Language code -> compiled translation file stem. English needs no file.
_FILES = {"zh": "relay_zh_CN"}

_translator: QTranslator | None = None
_language = "en"
_components: list[weakref.ReferenceType] = []


def stored_pref() -> str:
    value = config.load_prefs().get("language", "system")
    return value if value in CODES else "system"


def _system_language() -> str:
    return "zh" if QLocale.system().language() == QLocale.Language.Chinese else "en"


def resolve(code: str | None = None) -> str:
    """Resolve a preference into a concrete language code."""
    target = stored_pref() if code is None or code == "" else code
    if target == "system":
        return _system_language()
    if target in {"zh", "en"}:
        return target
    raise ValueError(f"Unsupported language code: {target!r}")


def activate(app, code: str | None = None) -> str:
    """Install the translation for the requested language and notify widgets.

    Returns the language actually in effect. Missing or corrupt translation
    files fall back to the English source. Activating the current language
    is a no-op.
    """
    global _translator, _language
    target = resolve(code)
    if target == _language and (target == "en" or _translator is not None):
        return target
    if _translator is not None:
        app.removeTranslator(_translator)
        _translator = None
    if target != "en":
        # _translator owns the active Qt object. Do not retain removed translators as app children.
        translator = QTranslator()
        if translator.load(str(TRANSLATION_DIR / f"{_FILES[target]}.qm")):
            app.installTranslator(translator)
            _translator = translator
        else:
            target = "en"
    if target != _language:
        _language = target
        retranslate()
    return target


def current() -> str:
    return _language


def bind(component) -> None:
    """Register a long-lived widget; its ``retranslate()`` runs on switches."""
    ref = weakref.ref(component)
    if ref not in _components:
        _components.append(ref)
    _components[:] = [
        item for item in _components if (obj := item()) is not None and isValid(obj)
    ]


def retranslate() -> None:
    dead: set[int] = set()
    for item in list(_components):
        component = item()
        if component is None or not isValid(component):
            dead.add(id(item))
            continue
        handler = getattr(component, "retranslate", None)
        if callable(handler):
            handler()
    if dead:
        _components[:] = [item for item in _components if id(item) not in dead]


def plural(context: str, text: str, count: int) -> str:
    """Translate a ``%n`` placeholder text and backfill the number."""
    translated = QCoreApplication.translate(context, text, "", count)
    return translated.replace("%n", str(count))
