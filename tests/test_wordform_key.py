"""Unit tests for the shared same-wordform rule (#475)."""

import unicodedata

from flextoolsmcp.server.parse.wordform import wordform_key


def test_nfc_composition():
    assert wordform_key("cafe\u0301") == "caf\u00e9"
    assert unicodedata.is_normalized("NFC", wordform_key("cafe\u0301"))


def test_surrounding_whitespace_is_trimmed():
    assert wordform_key(" \tabc\n ") == "abc"


def test_internal_spaces_are_kept():
    assert wordform_key("  kata dasar ") == "kata dasar"


def test_empty_after_trim():
    assert wordform_key("   \t") == ""
    assert wordform_key("") == ""


def test_none_is_empty():
    assert wordform_key(None) == ""
