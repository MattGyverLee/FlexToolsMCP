# -*- coding: utf-8 -*-
"""Issue #498 follow-up: run_module output must survive a committed write.

A write-enabled run_module that COMPLETED (``CloseProject()`` committed) used
to be reported as a plain failure -- or lost entirely -- because its report
could not be serialized or parsed. A caller told "error" after a committed
write may run the write again. This module holds the pieces that prevent it.

Like ``teardown_recovery.py`` this file is stdlib-only with no package-relative
imports. Everything ABOVE the ``def _ro_load_source`` loader is embedded
verbatim into the generated runner script (see :data:`RUNNER_HELPER_SOURCE`):
reporting helpers that must never raise into the user's script, the
commit-status line, and the final result dump with fallbacks that cannot
raise. Everything BELOW the loader is server-side only: tolerant parsing of the
runner's stdout, the commit-status plumbing, wording for failure responses, and
the payload normaliser that keeps text and ``structuredContent`` serializable.

Stdout protocol (each marker only counts at the START of a line):

* ``===FLEXTOOLS_USER_RESULT===`` then the ``report.Result`` JSON (last wins)
* ``===FLEXTOOLS_COMMIT_STATUS=== true|false|null`` -- printed right after
  ``CloseProject()`` returns or fails, before ``FLExCleanup()``
* ``===FLEXTOOLS_RESULT_JSON===`` then the result dict (printed last)
"""

import json as _ro_json
import os as _ro_os
import re as _ro_re
import sys as _ro_sys

_RO_RESULT_MARKER = "===FLEXTOOLS_RESULT_JSON==="
_RO_USER_MARKER = "===FLEXTOOLS_USER_RESULT==="
_RO_COMMIT_MARKER = "===FLEXTOOLS_COMMIT_STATUS==="


def _ro_safe_repr(obj, limit=None):
    """repr(obj) that cannot raise (a dead LCM object's repr can).

    No length limit unless ``limit`` is given; only the last-resort dump
    fallbacks pass one.
    """
    try:
        text = repr(obj)
    except BaseException:
        try:
            text = "<unrepresentable {}>".format(type(obj).__name__)
        except BaseException:
            text = "<unrepresentable object>"
    if not isinstance(text, str):
        text = "<unrepresentable object>"
    if limit is not None and len(text) > limit:
        text = text[:limit] + "..."
    return text


def _ro_report_ref(ref):
    """A JSON-safe ref, kept structured when it serializes.

    A JSON round-trip copy is returned when the ref serializes, so it stays a
    dict/list in the response and a later mutation by the script cannot leak
    into the report. Only a ref that cannot be serialized becomes its repr, and
    it does so NOW: LCM objects are dead once the project is closed, so
    repr-ing it at dump time would fail.
    """
    if ref is None or isinstance(ref, (str, bool)):
        return ref
    try:
        # indent=2 is what the final dump uses (the pure-Python encoder, which
        # has the tighter recursion limit), so a ref that passes here dumps.
        return _ro_json.loads(_ro_json.dumps(ref, indent=2))
    except BaseException:
        return _ro_safe_repr(ref)


def _ro_safe_print(text):
    """Console echo for the user; a broken stdout must not kill the script."""
    try:
        print(text)
    except BaseException:
        pass


_ro_private_fd = None


def _ro_init_private_stdout():
    """Keep a private duplicate of file descriptor 1 for protocol lines.

    Call ONLY from the runner's ``__main__`` block, never at import: the
    server imports this module and its stdout is the MCP protocol channel.
    A user script that closes ``sys.stdout`` (or drops a TextIOWrapper around
    its buffer) closes fd 1 itself; the duplicate stays open. Never raises;
    on failure protocol lines fall back to ``sys.__stdout__`` / ``sys.stdout``.
    """
    global _ro_private_fd
    if _ro_private_fd is not None:
        return True
    try:
        fd = _ro_os.dup(1)
    except BaseException:
        return False
    try:
        import msvcrt as _ro_msvcrt  # Windows only: no newline translation
        _ro_msvcrt.setmode(fd, _ro_os.O_BINARY)
    except BaseException:
        pass
    _ro_private_fd = fd
    return True


def _ro_write_private(text):
    """Write protocol text to the private fd after flushing the user's streams."""
    fd = _ro_private_fd
    if fd is None:
        return False
    for stream in (_ro_sys.stdout, getattr(_ro_sys, "__stdout__", None)):
        try:
            if stream is not None:
                stream.flush()  # user text first, so the order is kept
        except BaseException:
            pass
    try:
        view = memoryview(text.encode("utf-8", "replace"))
        while len(view):
            written = _ro_os.write(fd, view)
            view = view[written:]
        return True
    except BaseException:
        return False


def _ro_emit(text):
    """Write protocol text (ASCII) to the real stdout pipe and flush.

    Goes to the private duplicate of fd 1 when the runner made one, otherwise
    to ``sys.__stdout__`` then ``sys.stdout``. The text is prefixed by a
    newline so a marker is always at the start of a line. Never raises.
    """
    if _ro_write_private("\n" + text + "\n"):
        return True
    for stream in (getattr(_ro_sys, "__stdout__", None), _ro_sys.stdout):
        if stream is None:
            continue
        try:
            stream.write("\n" + text + "\n")
            stream.flush()
            return True
        except BaseException:
            continue
    return False


def _ro_status_word(value):
    if value is True:
        return "true"
    if value is False:
        return "false"
    return "null"


def _ro_emit_commit_status(value):
    """Print the one-line commit status. Never raises."""
    return _ro_emit("{} {}".format(_RO_COMMIT_MARKER, _ro_status_word(value)))


def _ro_read_undoable_count(project):
    """LCM UndoableActionCount as an int, or None when unreadable."""
    try:
        count = getattr(project.project.ActionHandlerAccessor, "UndoableActionCount", None)
        return int(count) if count is not None else None
    except Exception:
        return None


def _ro_clean_close_status(script_started, ui_injected, count):
    """Commit status after a CloseProject() that returned cleanly (write run).

    True only when the script started, HeadlessLcmUI was injected and LCM
    counted undoable actions. A count of 0 or an unreadable count does not
    prove nothing was written, so it is None (unknown), never False.
    """
    if not script_started:
        return False
    if not ui_injected:
        return None
    if count is not None and count > 0:
        return True
    return None


def _ro_plain(obj, depth=0):
    """A JSON-safe copy of obj that cannot raise."""
    try:
        if obj is None or isinstance(obj, (str, bool, float)):
            return obj
        if isinstance(obj, int):
            try:
                str(obj)
            except ValueError:
                return "<int with too many digits>"
            return obj
        if depth > 40:
            return _ro_safe_repr(obj, 200)
        if isinstance(obj, dict):
            return {_ro_safe_repr(k, 200) if not isinstance(k, str) else k: _ro_plain(v, depth + 1)
                    for k, v in list(obj.items())}
        if isinstance(obj, (list, tuple)):
            return [_ro_plain(v, depth + 1) for v in list(obj)]
    except BaseException:
        pass
    return _ro_safe_repr(obj)


def _ro_dump_result(result):
    """Serialize the runner result to ASCII JSON; every fallback cannot raise.

    Fallbacks keep ``success``, ``error`` and as many messages as possible.
    """
    try:
        return _ro_json.dumps(result, indent=2, ensure_ascii=True)
    except BaseException:
        pass
    try:
        plain = _ro_plain(result)
        plain["dump_warning"] = "result needed repr() fallbacks to serialize"
        return _ro_json.dumps(plain, indent=2, ensure_ascii=True)
    except BaseException:
        pass
    slim = {"dump_warning": "result could not be serialized in full"}
    try:
        for key in ("success", "project", "write_enabled", "error", "error_type",
                    "writes_committed", "summary"):
            if key in result:
                slim[key] = _ro_plain(result[key])
    except BaseException:
        pass
    try:
        slim["messages"] = [
            {"type": _ro_plain(m.get("type")), "message": _ro_plain(m.get("message")),
             "ref": _ro_plain(m.get("ref"))}
            for m in list(result.get("messages") or [])
        ]
        return _ro_json.dumps(slim, indent=2, ensure_ascii=True)
    except BaseException:
        pass
    try:
        slim.pop("messages", None)
        return _ro_json.dumps(slim, ensure_ascii=True)
    except BaseException:
        pass
    try:
        ok = "true" if result.get("success") is True else "false"
    except BaseException:
        ok = "false"
    return '{"success": %s, "dump_warning": "result could not be serialized"}' % ok


def _ro_emit_result(result):
    """Print the final result block. Never raises."""
    return _ro_emit(_RO_RESULT_MARKER + "\n" + _ro_dump_result(result))


def _ro_user_result_text(data, max_bytes):
    """Serialize report.Result data to ASCII JSON; raise ValueError if it cannot.

    The size cap is measured on the UTF-8 form of the unescaped JSON (the
    pre-existing meaning), not on the ASCII-escaped text that is sent.
    """
    try:
        payload = _ro_json.dumps(data, ensure_ascii=True)
        size = len(
            _ro_json.dumps(data, ensure_ascii=False).encode("utf-8", "surrogatepass")
        )
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("report.Result: data is not JSON-serializable: {}".format(exc)) from exc
    if size > max_bytes:
        raise ValueError(
            "report.Result: payload exceeds 1 MB limit ({} bytes). "
            "Consider writing to a file for very large outputs.".format(size)
        )
    return payload


def _ro_emit_user_result(payload):
    return _ro_emit(_RO_USER_MARKER + "\n" + payload)


# ===========================================================================
# Server side from here down (NOT embedded in the runner).
# ===========================================================================

def _ro_load_source():
    try:
        with open(__file__, encoding="utf-8") as f:
            src = f.read()
    except Exception:
        return ""
    cut = src.find("\ndef _ro_load" + "_source")
    return src[:cut] + "\n" if cut != -1 else src


# Embedded verbatim into generated runner scripts (see module docstring).
RUNNER_HELPER_SOURCE = _ro_load_source()

#: Deepest container nesting kept as structure in a normalised payload. The
#: SDK fails at 98 nested structuredContent levels on Windows (later on
#: Linux); 64 leaves 34 spare. Found
#: by serializing a real CallToolResult the way the installed mcp SDK does
#: (see tests/test_run_module_output.py::TestDepthCap) with margin for the
#: JSON-RPC wrapper.
MAX_PAYLOAD_DEPTH = 64

_SURROGATES = _ro_re.compile("[\ud800-\udfff]")


def _parse_int(text):
    try:
        return int(text)
    except ValueError:  # beyond Python's int digit limit
        return text


_DECODER = _ro_json.JSONDecoder(parse_int=_parse_int)


def _decode_at(text, idx):
    """raw_decode at idx after blanks; (ok, value). Never raises."""
    n = len(text)
    while idx < n and text[idx] in " \t\r\n":
        idx += 1
    if idx >= n:
        return False, None
    try:
        value, _end = _DECODER.raw_decode(text, idx)
    except (ValueError, RecursionError):
        return False, None
    return True, value


def _marker_positions(text, marker):
    """Offsets just past each occurrence of marker at the start of a line."""
    out = []
    for m in _ro_re.finditer("^" + _ro_re.escape(marker), text, _ro_re.MULTILINE):
        out.append(m.end())
    return out


def parse_runner_result(stdout):
    """The runner's result dict from stdout, or None.

    Tries marker occurrences last to first and accepts the first JSON dict
    holding a ``success`` key; text after the JSON is ignored.
    """
    if not isinstance(stdout, str):
        return None
    for pos in reversed(_marker_positions(stdout, _RO_RESULT_MARKER)):
        ok, value = _decode_at(stdout, pos)
        if ok and isinstance(value, dict) and "success" in value:
            return value
    return None


def parse_user_result_ex(stdout):
    """``(found, value, is_raw)`` for report.Result output; the last call wins.

    When no occurrence holds valid JSON the raw text after the last marker is
    returned with ``is_raw=True`` (pre-existing fallback).
    """
    if not isinstance(stdout, str):
        return False, None, False
    positions = _marker_positions(stdout, _RO_USER_MARKER)
    for pos in reversed(positions):
        ok, value = _decode_at(stdout, pos)
        if ok:
            return True, value, False
    if positions:
        rest = stdout[positions[-1]:]
        cut = len(rest)
        for marker in (_RO_USER_MARKER, _RO_RESULT_MARKER, _RO_COMMIT_MARKER):
            m = _ro_re.search("^" + _ro_re.escape(marker), rest, _ro_re.MULTILINE)
            if m:
                cut = min(cut, m.start())
        return True, rest[:cut].strip(), True
    return False, None, False


def parse_user_result(stdout):
    """``(found, value)``; see :func:`parse_user_result_ex`."""
    found, value, _raw = parse_user_result_ex(stdout)
    return found, value


_COMMIT_LINE = _ro_re.compile(
    "^" + _ro_re.escape(_RO_COMMIT_MARKER) + r"[ \t]+(true|false|null)[ \t]*\r?$",
    _ro_re.MULTILINE,
)


def has_result_marker(stdout):
    """True when the result marker starts a line (the parser's own rule)."""
    if not isinstance(stdout, str):
        return False
    return bool(_marker_positions(stdout, _RO_RESULT_MARKER))


def parse_commit_status(stdout):
    """``(found, value)`` from the last valid commit-status line.

    The runner prints ``false`` only when the script never started, as its one
    and only status line followed by a result block. A script can print the
    same line itself, so ``false`` is trusted only when stdout holds exactly
    one status line AND a valid result block; otherwise it reads as unknown
    (``None``). ``true`` and ``null`` are unchanged.
    """
    if not isinstance(stdout, str):
        return False, None
    matches = list(_COMMIT_LINE.finditer(stdout))
    if not matches:
        return False, None
    value = {"true": True, "false": False, "null": None}[matches[-1].group(1)]
    if value is False and (len(matches) != 1 or parse_runner_result(stdout) is None):
        value = None
    return True, value


def writes_committed_steps(value):
    """Next-step wording for a failed write run (see apply_write_status)."""
    if value is True:
        return [
            "The changes made before the failure WERE saved to the project. "
            "Do NOT re-run this script unchanged; check what it changed with a "
            "read-only query first."
        ]
    if value is None:
        return [
            "Changes made before the failure MAY have been saved to the project. "
            "Check with a read-only query before re-running; re-running "
            "unchanged could repeat writes."
        ]
    return ["Changes made before the failure were not saved to the project."]


def apply_write_status(payload, write_enabled, status, next_steps_key="next_steps"):
    """Stamp ``writes_committed`` and ``next_steps`` on a FAILED write response.

    Keeps a ``writes_committed`` already set (#302). For True/None the new step
    goes BEFORE existing steps; for False existing steps are kept as they are.
    No-op for read-only runs. Callers must not call this for success payloads.
    """
    if not write_enabled or not isinstance(payload, dict):
        return payload
    # project_busy (#499): nothing was launched or written, so it must never
    # carry writes_committed, not even as null.
    if payload.get("error_code") == "project_busy":
        return payload
    if "writes_committed" not in payload:
        payload["writes_committed"] = status
    value = payload["writes_committed"]
    steps = writes_committed_steps(value if value in (True, False) else None)
    existing = payload.get(next_steps_key)
    if existing is None or existing == []:
        existing = []
    elif isinstance(existing, str):
        existing = [existing]
    else:
        existing = list(existing)
    if value is False:
        payload[next_steps_key] = existing if existing else steps
    else:
        payload[next_steps_key] = steps + existing
    return payload


def _clean_str(text):
    return _SURROGATES.sub("�", text) if _SURROGATES.search(text) else text


def _clean_float(value):
    return None if value != value or value in (float("inf"), float("-inf")) else value


def _clone_clean(obj):
    """Iterative deep copy with NaN/Inf -> None and surrogates replaced."""
    root = [None]
    stack = [(obj, root, 0)]
    while stack:
        src, holder, key = stack.pop()
        if isinstance(src, dict):
            new = {}
            holder[key] = new
            for k, v in src.items():
                stack.append((v, new, _clean_str(k) if isinstance(k, str) else k))
        elif isinstance(src, (list, tuple)):
            new = [None] * len(src)
            holder[key] = new
            for i, v in enumerate(src):
                stack.append((v, new, i))
        elif isinstance(src, float):
            holder[key] = _clean_float(src)
        elif isinstance(src, str):
            holder[key] = _clean_str(src)
        else:
            holder[key] = src
    return root[0]


def _deep_part_as_text(part):
    try:
        return _ro_json.dumps(_clone_clean(part), ensure_ascii=True)
    except (ValueError, RecursionError, TypeError):
        return _ro_safe_repr(part, 2000)


def normalise_payload(obj, max_depth=None):
    """``(payload, changes)`` with the payload safe to serialize anywhere.

    Containers nested deeper than ``max_depth`` become JSON text, NaN/Inf
    become None and lone surrogates become U+FFFD. ``changes`` lists what was
    done; when empty the very same object is returned untouched.
    """
    limit = MAX_PAYLOAD_DEPTH if max_depth is None else max_depth
    changes = set()

    def walk(value, depth):
        if isinstance(value, dict):
            if depth > limit:
                changes.add("nesting deeper than {} levels rendered as JSON text".format(limit))
                return _deep_part_as_text(value)
            return {(_clean_str(k) if isinstance(k, str) else k): walk(v, depth + 1)
                    for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            if depth > limit:
                changes.add("nesting deeper than {} levels rendered as JSON text".format(limit))
                return _deep_part_as_text(value)
            return [walk(v, depth + 1) for v in value]
        if isinstance(value, float):
            cleaned = _clean_float(value)
            if cleaned is None:
                changes.add("non-finite numbers replaced with null")
            return cleaned
        if isinstance(value, str):
            cleaned = _clean_str(value)
            if cleaned is not value:
                changes.add("invalid surrogate characters replaced")
            return cleaned
        return value

    out = walk(obj, 1)
    if not changes:
        # Keys are compared too: a surrogate key does not set a change flag.
        if _has_dirty_key(obj):
            changes.add("invalid surrogate characters replaced")
        else:
            return obj, []
    return out, sorted(changes)


def _has_dirty_key(obj):
    stack = [obj]
    seen = 0
    while stack and seen < 200000:
        cur = stack.pop()
        seen += 1
        if isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(k, str) and _SURROGATES.search(k):
                    return True
                stack.append(v)
        elif isinstance(cur, (list, tuple)):
            stack.extend(cur)
    return False


def normalise_execution_result(execution_result):
    """Normalise once and note any change as ONE line in ``warnings``."""
    out, changes = normalise_payload(execution_result)
    if not changes:
        return execution_result
    warnings = out.get("warnings")
    warnings = list(warnings) if isinstance(warnings, list) else []
    warnings.append("Response normalised for transport: " + "; ".join(changes) + ".")
    out["warnings"] = warnings
    return out


#: Keys of the runner's result that survive a server-side failure (#498 follow-up).
#: ``status``, ``success`` and ``error_code`` are NOT here: the response is a failure.
SALVAGE_KEYS = (
    "messages", "summary", "result_data", "exit_code",
    "lcm_undoable_action_count", "stderr", "raw_output", "backup",
    "teardown_error", "teardown_warning", "writes_committed",
)


def salvage_execution_result(execution_result, payload):
    """Copy the runner's body into the failure ``payload``. Never raises.

    Each key is normalised and test-serialized on its own; one that fails is
    left out and all such keys are named in ONE line appended to a copy of
    ``payload["warnings"]``. The script's own ``error`` is kept as
    ``raw_error``. Returns ``payload``.
    """
    try:
        if not isinstance(execution_result, dict):
            return payload
        skipped = []
        for key in SALVAGE_KEYS:
            try:
                if key not in execution_result:
                    continue
                value, _changes = normalise_payload(execution_result[key])
                _ro_json.dumps(value, ensure_ascii=False, allow_nan=False)
                payload[key] = value
            except BaseException as exc:  # noqa: BLE001 -- salvage must not raise
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    raise
                skipped.append(key)
        try:
            raw = execution_result.get("error") or execution_result.get("raw_error")
            if raw:
                raw, _changes = normalise_payload(raw)
                _ro_json.dumps(raw, ensure_ascii=False, allow_nan=False)
                payload["raw_error"] = raw
        except Exception:  # noqa: BLE001
            skipped.append("raw_error")
        if skipped:
            warnings = payload.get("warnings")
            warnings = list(warnings) if isinstance(warnings, list) else []
            warnings.append(
                "Part of the runner's result could not be carried into this failure "
                "response and was left out: " + ", ".join(skipped) + "."
            )
            payload["warnings"] = warnings
    except Exception:  # noqa: BLE001
        pass
    return payload
