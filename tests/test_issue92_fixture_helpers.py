"""Mock unit tests for the pure helpers behind the #92 live e2e fixture (#492).

Not marked requires_flex: these run in the normal mock suite. The e2e module is
imported only for its helper functions; its live tests are not collected here.
"""

import test_issue92_write_path_e2e as e2e


M = e2e.SWEEP_MIN_AGE_MINUTES


def _entry(headword, age, guid="g"):
    return {"guid": guid, "headword": headword, "age_minutes": age}


class TestSelectSweepDeletions:
    def test_prefix_and_old_enough_selected(self):
        e = _entry("TEST_seed_abcd1234", M + 15)
        assert e2e.select_sweep_deletions([e]) == [e]

    def test_age_boundary_is_inclusive_at_minimum(self):
        at = _entry("TEST_seed_a", float(M))
        just_under = _entry("TEST_seed_b", M - 0.01)
        assert e2e.select_sweep_deletions([at, just_under]) == [at]

    def test_fresh_seed_of_concurrent_run_ignored(self):
        assert e2e.select_sweep_deletions([_entry("TEST_seed_a", 0.5)]) == []

    def test_non_test_entries_ignored(self):
        old = [_entry("dog", 9999), _entry("seed_TEST_x", 9999), _entry("", 9999)]
        assert e2e.select_sweep_deletions(old) == []

    def test_test_but_not_test_seed_ignored(self):
        old = [_entry("TEST_validate-only-1", 9999), _entry("TEST_unguarded-2", 9999),
               _entry("TEST_", 9999)]
        assert e2e.select_sweep_deletions(old) == []

    def test_missing_age_never_selected(self):
        assert e2e.select_sweep_deletions([_entry("TEST_seed_a", None)]) == []

    def test_mixed_list_keeps_only_eligible_in_order(self):
        a = _entry("TEST_seed_1", M + 30, "g1")
        b = _entry("TEST_seed_2", M + 1, "g2")
        mixed = [a, _entry("TEST_seed_3", 5, "g3"), _entry("TEST_x", 99, "g4"), b]
        assert e2e.select_sweep_deletions(mixed) == [a, b]


class TestIsContention:
    def test_project_locked_error_code(self):
        assert e2e.is_contention({"success": False, "error_code": "project_locked"})

    def test_held_by_other_error_code(self):
        assert e2e.is_contention({"success": False, "error_code": "held_by_other"})

    def test_nested_error_code(self):
        assert e2e.is_contention({"success": False, "error": {"code": "project_locked"}})

    def test_held_by_other_verdict(self):
        assert e2e.is_contention({"success": False, "verdict": "held_by_other"})

    def test_other_error_is_not_contention(self):
        assert not e2e.is_contention({"success": False, "error_code": "unprotected_writes"})

    def test_success_is_not_contention(self):
        assert not e2e.is_contention({"success": True, "error_code": "project_locked"})

    def test_non_dict_is_not_contention(self):
        assert not e2e.is_contention(None)


class TestRunWithContentionRetry:
    def _runner(self, results):
        calls = []

        def run(code, **extra):
            calls.append(code)
            return results[min(len(calls) - 1, len(results) - 1)]

        return run, calls

    def test_retries_contention_then_succeeds(self):
        busy = {"success": False, "error_code": "project_locked"}
        ok = {"success": True}
        run, calls = self._runner([busy, busy, ok])
        slept = []
        out = e2e.run_with_contention_retry(run, "c", sleep=slept.append)
        assert out == ok and len(calls) == 3 and slept == [15, 30]

    def test_gives_up_after_bounded_attempts(self):
        busy = {"success": False, "error_code": "held_by_other"}
        run, calls = self._runner([busy])
        slept = []
        out = e2e.run_with_contention_retry(run, "c", sleep=slept.append)
        assert out == busy and len(calls) == 4 and slept == [15, 30, 60]

    def test_non_contention_failure_fails_at_once(self):
        bad = {"success": False, "error_code": "unprotected_writes"}
        run, calls = self._runner([bad])
        slept = []
        out = e2e.run_with_contention_retry(run, "c", sleep=slept.append)
        assert out == bad and len(calls) == 1 and slept == []


def _scan_result(entries):
    import json

    return {
        "success": True,
        "messages": [{"message": "seed_residue=" + json.dumps(entries)}],
    }


class TestGeneratedCode:
    def test_delete_code_has_sorted_guid_set_and_prefix_recheck(self):
        code = e2e._delete_by_guid_code(["b-guid", "a-guid"])
        assert "wanted = set(['a-guid', 'b-guid'])" in code
        assert "startswith('TEST_seed_')" in code
        # The prefix re-check must come before the Delete call.
        assert code.index("startswith('TEST_seed_')") < code.index("LexEntry.Delete(")
        assert "if modifyAllowed:" in code

    def test_scan_code_has_age_comparison_and_negative_skip(self):
        code = e2e._SWEEP_SCAN_CODE
        assert e2e.SWEEP_MIN_AGE_MINUTES == 240
        assert f"if age < {e2e.SWEEP_MIN_AGE_MINUTES}:" in code
        assert "if age < 0:" in code
        assert "startswith('TEST_seed_')" in code

    def test_scan_code_is_read_only(self):
        assert "Delete(" not in e2e._SWEEP_SCAN_CODE


class TestRunResidueSweep:
    def _boundary(self, scan):
        calls = []

        def run(code, **extra):
            calls.append((code, extra))
            return scan if code == e2e._SWEEP_SCAN_CODE else {"success": True}

        return run, calls

    def test_empty_selection_makes_no_delete_or_write_call(self):
        # Only a fresh seed and a non-seed entry: nothing eligible.
        scan = _scan_result([_entry("TEST_seed_a", 1.0), _entry("dog", 9999)])
        run, calls = self._boundary(scan)
        e2e.run_residue_sweep(run)
        assert len(calls) == 1
        assert calls[0][0] == e2e._SWEEP_SCAN_CODE
        assert calls[0][1].get("write_enabled") is False

    def test_eligible_selection_issues_one_guid_scoped_delete(self):
        scan = _scan_result([
            _entry("TEST_seed_old", 500, "gold"),
            _entry("TEST_seed_new", 2, "gnew"),
        ])
        run, calls = self._boundary(scan)
        e2e.run_residue_sweep(run)
        assert len(calls) == 2
        code, extra = calls[1]
        assert code == e2e._delete_by_guid_code(["gold"])
        assert "gnew" not in code
        assert extra.get("write_enabled") is True
