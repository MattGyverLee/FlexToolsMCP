"""The one same-wordform rule (GLOSSARY.md: Wordform, Same wordform).

Two spellings are the same wordform when they are equal after Unicode NFC
normalization and trimming of surrounding whitespace. Internal spaces are kept.

The rule builds dedupe and lookup KEYS only. Never use its result to rewrite
stored text: files already on disk and stored ``word`` values stay as written.
"""

import unicodedata
from typing import Optional


def wordform_key(text: Optional[str]) -> str:
    """Return the same-wordform key for ``text`` ("" when nothing remains)."""
    return unicodedata.normalize("NFC", text or "").strip()
