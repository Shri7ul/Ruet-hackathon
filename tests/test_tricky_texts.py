"""Deterministic half of the 30 fresh tricky texts (no network)."""

import pytest

from app.compiler import _validate_parts, parse_rule_text
from tests.tricky_texts import TRICKY


@pytest.mark.parametrize("name,text,expected", TRICKY, ids=[case[0] for case in TRICKY])
def test_tricky_text_compiles(name, text, expected):
    assert _validate_parts(parse_rule_text(text)) == expected
