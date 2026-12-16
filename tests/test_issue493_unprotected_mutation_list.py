"""Issue #493: one unprotected-mutation list drives verdict and message."""

from __future__ import annotations

import logging

import pytest

from flextoolsmcp.server.validators import (
    certify_script_readonly,
    get_unprotected_write_guidance,
    merge_unprotected_mutations,
    unprotected_mutation_labels,
)
from tests.test_script_certification import load_api_index


def test_setgloss_reports_one_mutation_not_three():
    api_index = load_api_index()
    code = """def Main(project, report, modifyAllowed):
    project.Senses.SetGloss(sense, 'x')
"""
    cert = certify_script_readonly(code, api_index)
    assert not cert["is_certified_readonly"]
    labels = unprotected_mutation_labels(cert)
    assert len(labels) == 1
    assert "SetGloss" in labels[0]
    guidance = get_unprotected_write_guidance(cert, code)
    assert guidance["error_code"] == "unprotected_writes"
    assert len(guidance["mutations_found"]) == 1
    assert "Found 1 unprotected mutation" in guidance["message"]
    assert "Found 0" not in guidance["message"]


def test_lexentry_create_reports_one_mutation():
    api_index = load_api_index()
    code = """def Main(project, report, modifyAllowed):
    project.LexEntry.Create('x')
"""
    cert = certify_script_readonly(code, api_index)
    labels = unprotected_mutation_labels(cert)
    assert len(labels) == 1
    guidance = get_unprotected_write_guidance(cert, code)
    assert len(guidance["mutations_found"]) == 1
    assert guidance["mutations_found"][0].count("Create") >= 1


def test_certified_iff_empty_unprotected_list():
    api_index = load_api_index()
    guarded = """def Main(project, report, modifyAllowed):
    if modifyAllowed:
        project.LexEntry.Create('x')
"""
    cert = certify_script_readonly(guarded, api_index)
    assert cert["is_certified_readonly"]
    assert cert["unprotected_mutations"] == []


def test_validator_internal_inconsistency_when_list_empty_but_not_certified(caplog):
    contradictory = {
        "is_certified_readonly": False,
        "unprotected_mutations": [],
        "mutating_calls": [],
        "unprotected_liblcm_calls": [],
        "raw_lcm_patterns": [],
    }
    with caplog.at_level(logging.WARNING):
        guidance = get_unprotected_write_guidance(contradictory)
    assert guidance["error_code"] == "validator_internal_inconsistency"
    assert "Found 0" not in guidance["message"]
    assert "internal" in guidance["message"].lower()
    assert any("inconsistency" in r.message.lower() for r in caplog.records)


def test_merge_absorbs_liblcm_on_same_line_as_index():
    flexicon = [
        {
            "class": "LexSenseOperations",
            "method": "SetGloss",
            "is_mutating": True,
            "source": "index",
            "line": 2,
        }
    ]
    liblcm = [{"method": "Set*()", "line": 2, "context": "project.Senses.SetGloss"}]
    merged = merge_unprotected_mutations(flexicon, liblcm)
    assert len(merged) == 1
    assert merged[0]["label"] == "LexSenseOperations.SetGloss()"