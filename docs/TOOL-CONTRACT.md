# Tool Response Contract

**Contract version:** `tool-responses/1.0`

Every response emitted by FlexToolsMCP tools (success and error) carries a
`_contract` key stamped with the version string above. Consumers can read
`_contract` to detect which shape and error-code vocabulary to expect.

---

## Envelope shapes

### Success envelope

All successful tool responses share these guaranteed keys:

| Key | Type | Value |
|---|---|---|
| `_contract` | string | `"tool-responses/1.0"` |
| `status` | string | `"ok"` |
| `op_id` | string or null | operation identifier (may be absent) |

Additional tool-specific data keys are spread at the top level alongside
these envelope keys. Success models use `extra="ignore"` so unknown keys
are forward-compatible.

Success responses may also carry optional top-level `update_notice`,
`workspace_notice`, and `project_adopted_notice` blocks — see
[update_notice](#update_notice-advisory-block),
[workspace_notice](#workspace_notice-advisory-block), and
[project_adopted_notice](#project_adopted_notice-advisory-block) below.

`flextools_run_module` success responses may also include an optional
`effect_check` advisory when a write-enabled run was classified as mutating at
preflight but LCM recorded zero undoable actions (issue #143). The block is
informational only — it does not change `status` or fail the run.

| Key | Type | Meaning |
|---|---|---|
| `signal` | string | `"lcm_undoable_action_count"` (only signal today) |
| `lcm_undoable_action_count` | int | Observed count after execution (zero triggers the advisory) |
| `verdict` | string | `"no_observable_effect"` when mutating preflight and zero actions; `"effect_unconfirmed"` when the count is zero but the script changes writing systems or custom-field definitions, which LCM does not reliably count -- read the value back before re-running (issue #502); `"certification_underreported"` when LCM recorded actions but `write_certification.performs_writes` is false (issue #280) |
| `note` | string | Human-readable explanation for the caller |

#### Graceful discovery redirect (issue #80)

`flextools_run_module` may return a **`status: "ok"`** response that did **not**
execute the submitted code — a *gentle workflow redirect*, not an error. This
happens on a READ-ONLY run when the referenced APIs weren't discovered yet and
couldn't all be auto-resolved: the server inlines the API docs it could find
and asks the caller to apply them and resubmit, rather than rejecting. Because
it is a success envelope (not an error), it never trips error handling — but a
consumer must not treat it as a completed run. Distinguishing keys:

| Key | Type | Value |
|---|---|---|
| `status` | string | `"ok"` |
| `executed` | bool | `false` (the code was **not** run) |
| `discovery_redirect` | object | `{needs_resubmit: true, reason, undiscovered, prefer_tools}` |
| `_inline_discovery` | object | inlined `get_object_api`-shaped docs to apply |
| `capability_suggestions` | array | optional `search_by_capability`-backed method hits |

Recovery: apply the inlined shapes and resubmit the same `run_module` call.
Proactive discovery (`get_object_api` / `search_by_capability` first) avoids the
hop entirely. In structured telemetry (`operations.jsonl`) this closes with
`outcome: "discovery_redirect"` — counted as neither a green run nor a reject.
Provenance note: passing `source: "existing"` (code from disk / pasted by the
human) skips the discovery gates entirely — but write-safety and casting checks
always run regardless, so `source` can never relax a safety gate.

### Error envelope

Every rejection emits **both** a flat (canonical) shape and a deprecated
nested shape in the **same payload**. Both shapes carry identical content.

**Flat (canonical) top-level keys — read these:**

| Key | Type | Notes |
|---|---|---|
| `_contract` | string | `"tool-responses/1.0"` |
| `status` | string | `"error"` |
| `error_code` | string | one of the 50 codes below |
| `message` | string | human-readable description |
| `hint` | string or null | optional recovery suggestion |
| `op_id` | string or null | operation identifier (may be absent) |

Per-code detail keys (see table below) are also spread at the top level.

**Nested (deprecated) key — retained for backward compat:**

```json
"error": {
  "code": "<same as error_code>",
  "message": "<same as message>",
  "<detail keys>": "..."
}
```

The nested `error` object contains the same fields as the flat shape under
a different key (`code` instead of `error_code`). It exists only for
callers written before the flat shape was introduced.

### MCP result flags (issue #498)

`flextools_run_module`, `flextools_search_by_capability` and
`flextools_get_object_api` advertise an `outputSchema`. Their results arrive in
one of two forms; the JSON text body is present and complete in both:

| Result | `isError` | `structuredContent` |
|---|---|---|
| Success, including `validate_only` (`status: "validated"` or `"validation_failed"`) | `false` | same object as the text body |
| Error envelope (rejection or runtime failure) | `true` | absent |

`validation_failed` is a successful answer to "would this go green?", so it is
not flagged as an error. A success payload that does not match the advertised
schema is a server bug: it is also sent with `isError: true`, so the client
keeps the body, and is logged as `[OFF-SCHEMA]`. Read `status` in the body to
tell whether the call succeeded. Other tools advertise no `outputSchema` and
return their error envelopes without `isError`.

A third form applies to every tool (issue #498 follow-up): the call adapter
serializes each finished result the way the SDK does before returning it. If
that fails (structured content nested too deeply, text containing a lone
surrogate), the text goes out alone with `isError: true` and no
`structuredContent`, and the server logs `[UNSERIALIZABLE]`. The text bytes are
unchanged, except that text which cannot be UTF-8 encoded has its lone
surrogates replaced with `?`. `flextools_run_module` normalises its payload
first (see "Response normalising" below), so this is a backstop only.

The advertised `outputSchema` of `flextools_run_module` no longer admits
`status: "error"` (it never carried `structuredContent`); it admits `ok`,
`validated` and `validation_failed`.

---

## validate_only `checks[]` notes

A read-only `validate_only` pass may carry a `would auto-fix: ...` string in a
passed `checks[]` entry's `note` (the casting or `invalid_api_chain` gate): it
names the rewrite the real read-only run would apply (issue #46 auto-fix, #489).
It is appended to any note the entry already has, never appears on a failed
entry (the reject stands), never appears on a write run, and nothing is applied
to the session. The note ends with a reminder that auto-fix applies to
read-only runs only: a `write_enabled=true` run is rejected until the source
is edited.

## Error codes and detail fields

Detail models use `extra="forbid"`, so the field lists below are
authoritative. All detail fields are optional unless noted.

| Error code | Detail fields |
|---|---|
| `syntax_error` | `line`, `col`, `offending_token`, `parser_message` |
| `server_state_error` | `server_state`, `component`, `state_description` |
| `internal_error` | `error_type`, `traceback`, `tool` -- unhandled exception in a tool handler (issue #89); traceback is for operator triage, not for end-user display |
| `session_not_initialized` | `tool`, `_diagnostic`, `available_task_examples` (list), `hint` -- dispatch gate before any handler runs (issue #243) |
| `unknown_tool` | `tool` -- tool name not registered in the dispatch router (issue #243) |
| `invalid_input` | `tool`, `received_arguments` -- Pydantic argument validation failed before the handler ran (issue #243) |
| `partial_module_structure` | `missing_elements` (list), `has_main`, `has_docs_dict`, `has_flextools_binding`, `suggested_scaffold` (ready-to-paste missing piece), `also_unprotected_writes` (bool), `mutations_found` (list) -- issue #303: emitted only for a half-module (`def Main` plus exactly ONE of the `docs` dict / `FlexToolsModule` binding). `def Main` with NEITHER piece runs as a snippet with a `[module scaffold]` warning carrying the scaffold (validate_only: gate passes with `advisory` + `suggested_scaffold`). When the code also has unguarded writes the same rejection lists both fixes (`also_unprotected_writes: true`). Issue #334: when the code can be turned into a bare snippet mechanically (single top-level `Main` with parameters `(project, report, modifyAllowed)`, no `return`/`yield`/`global` at its own scope, at most 80 lines, no unguarded writes), the rejection adds `auto_fixed_code` (the code with the `def Main` line and the lone scaffold piece deleted and the body dedented), `auto_fix_kind: "bare_snippet"`, `main_line` and `main_line_text`, and `next_steps[0]` is "resubmit auto_fixed_code"; otherwise `auto_fix_unavailable_reason` says why and `next_steps[0]` is the `skip_module_check=True` escape hatch. With a `user_intent` (or session `user_request`), the last next step names the closest recipes (`flextools_list_recipes(recipe_id=...)`). validate_only's gate entry carries the same auto-fix fields. |
| `top_level_main_invocation` | `call_lines` (list of int) -- issue #279; write-enabled runs only: module-level `Main(...)` when `def Main` is also defined (runner would invoke Main twice). Read-only runs proceed with a non-blocking advisory instead. |
| `unprotected_writes` | `mutations_found` (list), `mutating_calls` (list), `write_certification_required`, `bare_snippet_fix` (str; issue #303 -- `modifyAllowed` is predefined in bare snippets, no `def Main` needed), `main_wrapper_note` (str; only when the code defines `def Main` without scaffold -- it runs as a snippet) |
| `validator_internal_inconsistency` | `diagnostics` (dict with `mutating_calls`, `unprotected_liblcm_calls`, `raw_lcm_patterns`) -- issue #493: the write validator refused the run but its authoritative unprotected-mutation list was empty (internal bug); the module stays blocked and the message never says "Found 0". Additive: `tool-responses/1.0`. |
| `casting_issues_detected` | `casting_issues` (list), `polymorphic_collections`, `general_guidance` -- issue #40 B-1: on a READ-ONLY run (`write_enabled=false`), this code is emitted (and the run rejected) only if at least one `casting_issues[*].severity` is `"error"` (a known-pattern hit, or a genuine attribute typo). If every issue is `"warning"` (an index-derived lookup with no corroborating known pattern), the run **proceeds instead of rejecting** -- see "Read-only casting severity downgrade" below. WRITE-enabled runs are unaffected: this code still rejects at every severity. |
| `api_discovery_required` | `detected_candidates` (list), `auto_discovered_pending_validation` (list; entities auto-granted on read-only runs but not yet validated via `get_object_api`, issue #244), `session`, `missing_entity`, `suggested_tool_call` |
| `undiscovered_entity` | `undiscovered`, `imported_undiscovered` (list), `session`, `closest_matches` (list) -- the `validate_only` gate of the same name mirrors the real run: on a read-only run whose entities the real run would auto-discover it reports `passed: true` with a `note` ("would auto-discover ...") and records no discovery; otherwise it fails with a `note` that the run would redirect to discovery. Separately, `validate_only` emits an advisory-only `getall_unsafe_idiom` gate (not a rejection; silent in flexicon mode) |
| `undefined_variables` | `undefined_vars` (list), `guidance` |
| `missing_imports` | `missing_imports` (list), `api_mode`, `guidance` -- issue #304: a name used only as `project.<Name>` (e.g. `project.WordformOperations`) is not listed; importing it would not make the attribute exist, and `invalid_api_chain` names the accessor instead. |
| `wrong_library_imports` | `wrong_imports` (list), `api_mode`, `affected_symbols` (list), `guidance` |
| `invalid_api_mode` | `allowed_modes` (required list), `received`, `hint` |
| `invalid_api_chain` | `issues` (list), `guidance` -- issue #304: `project.<Name>Operations` (a class name used as an accessor) is always an `accessor` issue. When the index maps the class to a FLExProject accessor, `did_you_mean` is that accessor and `match_ratio` is 1.0 (`project.WordformOperations` -> `project.Wordforms`); otherwise the nearest accessors are offered with `match_ratio` below the 0.9 auto-fix threshold, and the issue still blocks. Accessor classes documented under an import alias (`Wordforms` -> `WfiWordformOperations`) resolve to the indexed class, so their method typos are checked too. |
| `unknown_method` | `issues` (list of `{class, method, expr, lineno, col_offset, did_you_mean, available_methods, suggestion}`), `did_you_mean` (list[str]; the first issue's candidates, `[]` when none cleared the difflib floor), `next_steps` (list) -- issue #306; read-only AND write-enabled runs (and the `validate_only` gate of the same name): the code calls a method that an indexed flexicon Operations class does not have, inherited methods included (e.g. `project.Parser.TryWord(...)`; ParserOperations has `ParseWord` / `ParseWordXml` / `TraceWordXml`). Every receiver shape is typed the same way -- `project.<Accessor>.M(...)`, an alias (`p = project.Parser; p.M(...)`), `XOperations(project).M(...)` and its alias, and static `XOperations.M(...)` -- so the direct and aliased forms agree. Checked after `invalid_api_chain`, so a high-confidence `project.X.Y` typo is still auto-fixed or reported there first; the read-only auto-fix is declined when the corrected name would be an unguarded write (it runs after `unprotected_writes`), and the call is reported here with the correction as `did_you_mean`. Not raised for a class whose base classes are not all indexed, nor for Get*/Find*/Is*/Has*/Count*/Contains* names (issue #32: a getter newer than the index still runs; a wrong one surfaces as `runtime_error` with `did_you_mean`). Before #306 such calls were classified mutating and rejected as `unprotected_writes`; no `if modifyAllowed:` guard can fix a missing method, so `next_steps` says not to add one. Also not raised when the receiver (or its facade root) is a name bound to more than one thing in the script (two Operations classes, a non-Operations rebinding, a parameter/loop/import of the same name) -- those calls keep the pre-#306 write classification. Because the gate trusts the API index, `message` and `next_steps` also name the stale-index recovery (`python -m flextoolsmcp.refresh` / `flextools-mcp-refresh`, then restart the server). Additive: the contract stays at `tool-responses/1.0`. |
| `unknown_import` | `issues` (list of `{statement, kind, module, name, lineno, did_you_mean, suggestion[, access_path]}`; `kind` is `"name"` for `from flexicon import X` or `"module"` for a `flexicon.X` path that does not exist), `did_you_mean` (list[str]; the first issue's candidates), `next_steps` (list) -- issue #305; read-only AND write-enabled runs (and the `validate_only` gate of the same name, right after `top_level_main_invocation`): the code imports a name or module path the installed flexicon does not have (e.g. `WfiWordformOperations` -> `WordformOperations`; `import flexicon.Lexicon` -> `flexicon.code.Lexicon`). A FLExProject accessor imported as a class (`from flexicon import InflectionFeatures`) is answered with `access_path: "project.InflectionFeatures"` (no import needed). The surface is read statically from the installed package (the server never imports flexicon), with the API index as fallback; when neither is available the gate is skipped. The flexlibs2 alias is checked as flexicon. A runtime ImportError on a flexicon name (`cannot import name 'X' from 'flexicon'`, `No module named 'flexicon.X'`) is reported as `error_type: "UnknownImportError"` with the same `did_you_mean`, `help` and, when known, `access_path`. Additive: the contract stays at `tool-responses/1.0`. |
| `reflection_bypass_detected` | `findings` (list), `reflection_bypass_count` (int), `next_steps` (list) -- issue #277; write-enabled runs only; READ-ONLY runs proceed with warnings |
| `nested_unit_of_work` | `constructs` (list), `guidance` -- (and the `validate_only` gate of the same name) `next_steps` are mode-accurate (issue #310): on per-operation-uow builds they name `with project.UndoableOperation(label):` as the supported raw-LCM replacement, since the runner opens no session task there |
| `no_unit_of_work` | `uow_mode` (`read_only` \| `per_operation` \| `session_envelope`), `write_enabled` (bool), `undoable` (bool or null), `lcm_message`, `guidance`, `next_steps` (list) -- issue #310; **runtime**, not preflight: liblcm raised `InvalidOperationException: Not in the right state to register a change` (a raw LCM mutation with no unit of work open), seen in the runner's `error` or in an ERROR report message. `read_only`: the run is `write_enabled=false`, so no write can register by any route -- guard under `if modifyAllowed:` and re-run write-enabled. `per_operation` (every supported install): the runner opens no session task and each Flexicon operation opens its own, so raw writes need `with project.UndoableOperation(label):` (opens a unit of work or joins the enclosing one; not refused by `nested_unit_of_work`). Raw `UndoableUnitOfWorkHelper`/`BeginUndoTask` is refused by `nested_unit_of_work`, and `project.Transaction()` opens no unit of work. `session_envelope` (legacy build): the script closed the runner's session task. The original liblcm text survives in `raw_error`; `help` mirrors `guidance` |
| `hvo_literal_write_risk` | `findings` (list), `next_steps` (list) -- issue #103; (and the `validate_only` gate of the same name) the real run rejects only when write-enabled, while `validate_only` reports a read-only run as `passed: true` with a `note` (warn tier); a bare integer literal reached an `*_or_hvo` parameter (see `validators.detect_hvo_literal_args`) |
| `deprecated_member` | `findings` (list of `{member, deprecation_id, access, expr, line, col_offset}`), `deprecations` (list of `{id, note, replacement_paths, replacement_owner, example, evidence}`), `replacement_example` (string), `next_steps` (list) -- read-only AND write-enabled runs: the code reads, writes or calls a member listed in `curated_deprecations.CURATED_DEPRECATIONS` (see `validators.detect_deprecated_members`). Today: `ILexEntry.DoNotUseForParsing` and flexicon `LexEntryOperations.Get/SetDoNotUseForParsing`, which no FLEx parser reads; the redirect is `IsAbstract` on the entry's forms (`LexemeFormOA`, each `AlternateFormsOS` item -- IMoForm, not ILexEntry). Not bypassable by `skip_module_check` or `source='existing'`. |
| `atomic_property_iteration` | `findings` (list of `{line, col, property, expr, kind, list_sibling?, suggestion}`; `kind` is `owning_atomic` or `reference_atomic`), `next_steps` (list) -- issue #313; read-only AND write-enabled runs: the code iterates an LCM `*OA` / `*RA` property (a `for` loop, a comprehension, or `list/tuple/set/sorted/enumerate/len/reversed/iter(...)`), which holds ONE object or None and raises `'IMoForm' object is not iterable` at runtime (see `validators.detect_atomic_property_iteration`). Runs before the casting gate, so no casting advisory is emitted for the same line. At runtime, a `... object is not iterable` error carries `error_type` `AtomicPropertyIterationError` / `NotIterableError` and a `help` hint. |
| `raw_addcustomfield_write_risk` | `findings` (list), `next_steps` (list) -- issue #70; (and the `validate_only` gate of the same name) the real run rejects only when write-enabled, while `validate_only` reports a read-only run as `passed: true` with a `note` (warn tier); raw `AddCustomField` on the LCM metadata cache (see `validators.detect_raw_addcustomfield_risk`) |
| `project_locked` | `guidance` (required string), `lock_file_path`, `verdict`, `sharing_enabled`, `holder_pid`, `holder_process`, `remedy`, `next_steps` (list) -- issue #315; numbered steps on every refusal. `held_by_other` / `open_exclusive`: whether read-only runs still work (only with project sharing on), retry later, ask the user; no `flextools_parse_release` step, since the write gate has already released this server's own idle workers. Busy own worker (run_module, filing, `flextools_parse_release`): check the run, wait or cancel it, then retry. The same fields also appear on a run_module result whose LCM open failed with `FP_FileLockedError`; there an idle own worker holding the lock gets a `flextools_parse_release` step |
| `requires_exclusive_access` | `guidance` (string), `verdict` (`open_shared` or `unknown`), `holder_pid`, `holder_process`, `operations` (list of `{key, category, failure_class, call, line, source, conditional}`, at least one), `remedy`, `stage` (`preflight` or `runtime`) -- write-enabled runs only: the script changes writing systems or custom fields (`server/exclusive_access.EXCLUSIVE_ONLY_OPERATIONS`) while FieldWorks holds the project with sharing on, or the probe cannot confirm it is closed. Refused before the confirmation gate, the backup and any subprocess (`stage: preflight`). `open_exclusive` / `held_by_other` still give `project_locked`. **Conditional `WritingSystems.Ensure()`** (`conditional: true`): when it is the script's only exclusive-only call, the project's active writing-system lists (`CurVernWss` / `CurAnalysisWss`), read from its `.fwdata` without opening the project, decide it. An already-active tag runs (the success result carries `exclusive_access` = `{decision: "allowed_conditional", verdict, satisfied, deferred_to_runtime, note}`). A tag that would be added is refused up front, with the reason in `message`. Everything is refused when the installed flexicon lacks the `peer-schema-guard` capability. A non-literal argument, or an unreadable file, is left to flexicon's peer schema guard, which raises before writing; the run's error is then mapped to this code with `stage: runtime` (writes made earlier in the script are already saved). Recovery: close FieldWorks, re-submit unchanged, reopen FieldWorks. `validate_only` reports it as `project_lock.exclusive_access` = `{required, operations, blocking}`: `blocking` is null only when the probe itself failed. When only `Ensure()` calls remain it adds `conditional: true`, `deferred_to_runtime` and, when blocking, `notes`, from the same file read. See [SHARED-MODE.md](SHARED-MODE.md). |
| `project_busy` | `reason` (`project_turn` \| `lcm_mutex` \| `queue_error`), `holder` (the holder's record: `server_pid`, `runner_pid`, `kind`, `op_id`, `started_epoch`; or null), `waited_seconds`, `ahead` (how many requests were waiting before this one), `max_wait_seconds`, `mutex` / `mutex_state` / `blockers` (for `lcm_mutex`), `warnings`, `retryable` (always true), `guidance`, `next_steps` -- `run_module` could not get the project within `queue_timeout_seconds`: another request is using the project, a lock inside the project (an LCM named mutex) stayed busy or abandoned, or (writes only) the queue itself failed. The `message` and `next_steps` are plain text for a linguist (for example "Project 'X' is being used by another request (a script). Waited 60 s. Nothing was run and nothing was changed. Try again in a minute."); where the project's lock file names a live process the message names it, FieldWorks included ("Project 'X' is open in FieldWorks. Close it there, or work on a copy."), and a busy machine-wide writing-system lock is described as a program on this computer opening or closing a FieldWorks project, never as this project being open. The technical names (`reason`, `holder`, `mutex`) stay in the detail fields. Nothing was executed and nothing was written, so this response NEVER carries `writes_committed`, not even as null. Not a fault in the script: it does not count towards the retry-loop detector. For `lcm_mutex`, a running parse may be what is attached; it can be cancelled with `flextools_parse_cancel`. See [Project queue](#project-queue-project_busy) below. |
| `project_drive_unavailable` | `attempted_path`, `hint` |
| `project_path_mismatch` | `attempted_path`, `discovered_at`, `hint` |
| `project_not_found` | `attempted_path`, `hint`, `recovery` (default `"list_projects"`), `suggestions` (list; fuzzy matches, may be empty), `reason`, `available_projects` (list, capped at 15) + `total_count` -- issue #311: the project list is inlined even when `suggestions` is empty. `project_name` is normalized first at every tool entry point: surrounding quotes/backticks/whitespace are stripped (`` "`Sena 3`" `` -> `"Sena 3"`), and a value with no alphanumeric character (e.g. two backticks) is treated as omitted -- it falls back to the session project, or yields `project_name_required` (which also carries `available_projects`) when there is none. |
| `runtime_error` | `stderr`, `traceback`, `exit_code`, `error_type` — plus optional `did_you_mean` (list[str]) and `help` (str) when the runner diagnosed an `AttributeError` with a recoverable suggestion (see [below](#did_you_mean-and-help-on-runtime_error)) |
| `parser_engine_mismatch` | `configured_engine` (required string), `supported_engines` (required list), `hint` (required string) |
| `parser_core_missing` | `signal` (required; `absent` \| `foreign_install` \| `incompatible_surface` \| `load_failed`), `expected_path` (required string), `detected_version` -- **reported and never compared: there is no version floor**, this is a standing guarantee with a regression test behind it (SPEC 16), `missing_members` (required list), `lcmodel_install_path`, `install_hint` (required string), `load_error` |
| `parser_agent_missing` | `agent_guid` (required string), `agent_name` (required; always `"HermitCrab"`), `active_engine` (required string), `probe_source` (required; `bootstrap_absent` \| `lookup_failed`), `hint` (required string) |
| `parser_tool_missing` | `component` (required; `"fieldworks_hermitcrab"` \| `"GenerateHCConfig.exe"`), `expected_path` (required string), `install_hint` (required string). First emitted by `flextools_parse_sandbox` (CP5): FieldWorks' bundled `SIL.Machine.Morphology.HermitCrab.dll` must be present, and `GenerateHCConfig.exe` must be found when a config may be generated. Both are repaired by repairing FieldWorks, so both carry the same `install_hint`. The CP5 re-plan retired the `"hc"` value along with the `hc` console tool. |
| `parse_morph_unresolved` | **Exactly five keys, in this order**: `morph`, `position` (0-based index in the decomposition), `resolved_to` (required; `none` \| `ambiguous` \| `no_msa`), `candidates` (required list of `{headword, sense, msa_hvo, entry_hvo}` -- **`msa_hvo: null` IS the `no_msa` signal**), `hint` (required string). The three `resolved_to` values are kept distinct because they call for three different actions: fix the spelling, pick the homograph, or add an analysis to the entry. **No parse runs** for a request that raises this. |
| `parse_run_not_found` | `run_id` (required string), `available_runs` (required list -- the handles that DO exist, named rather than counted), `hint` (required string). The only refusal `flextools_parse_status` issues. |
| `parse_job_cancelled` | `run_id` (required string), `words_completed` (required int -- the partial results are readable), `state_at_cancel` (required string), `hint` (required string). Raised when something tries to **act** on a run that has already ended. **Not** raised by `flextools_parse_status`: asking about a terminal run is a successful query. |
| `parse_scope_empty` | **In this order**: `scope` (required object -- the scope as given), `matched_texts` (list -- what DID match, so a misspelled genre is told apart from an unused one), `hint` (required string). Raised by `flextools_parse_text` when a scope resolves to no texts. **Not** reused for a never-tokenized text: a text with structure but no unique wordforms gets its own conservative wording, and the response does not assert it has no words. |
| `parse_scope_ambiguous` | **In this order**: `scope` (required object), `requested` (required string -- the genre as typed), `candidates` (list -- EVERY matching genre, never a sample). Matching is case-insensitive over genre name and abbreviation, so the collisions are often ones the caller could not predict. |
| `parse_scope_mismatch` | **In this order**: `baseline_fingerprint` (required object), `current_fingerprint` (required object), `differing_fields` (list -- which fingerprint fields disagree), `hint` (required string). Raised by `flextools_parse_diff` when two runs do not describe the same scope. Overridable: a forced comparison covers the intersection only and says so. |
| `parser_timeout` | **In this order**: `timeout_seconds` (required number), `words_completed` (required int -- the partial results survive), `run_id` (required string), `hint` (required string), `next_step` (list of rungs -- CP6, FR-034: the static grammar scan, then a health check, naming `flextools_grammar_health` / `flextools_health`; not part of the raw detail model, but set by every emission site). **Not** used by the bounded measurement: a measurement stopped at its bound is a successful result (`outcome: "terminated_at_bound"`), not this refusal. First emitted by `flextools_parse_sandbox` (CP5), as a terminal run state. |
| `parser_job_failed` | **In this order**: `state_at_failure` (required string), `failure` (required; `out_of_memory` \| `crashed` \| `cancelled` \| `engine_unavailable` \| `id_map_invalid` -- kept distinct because the remedies differ; the last two are CP5's sandbox worker: its config never loaded into a usable Morpher, or its `lcm-ids.json` id map failed validation), `words_completed` (required int), `words_total` (required int), `run_id` (required string), `log_path` (required string), `next_step` (list of rungs -- CP6, FR-034: the static grammar scan, `flextools_health`, and, when `words_completed > 0`, `flextools_parse_log`; never a bare retry, since retrying the step that exhausted memory repeats the failure. Assembled by the handler, so it is not part of the raw detail model, but every emission site sets it). |
| `parser_filing_in_progress` | **In this order**: `run_id` (required string), `started_at` (required string, ISO-8601 UTC), `words_completed` (required int), `hint` (required string -- names `flextools_parse_status(run_id=...)`). Raised by `flextools_parse_text(apply=true)` when a filing job is already running on the project, before the engine check, the scope, the preview, the backup or any parse. The claim is not a project lock: read-only parses, single-word tries and the run-reading tools are not refused on its account. |
| `grammar_load_unclean` | **In this order**: `signal` (required; `morpher_null` \| `new_load_errors` \| `eligible_forms_dropped`), `new_error_count` (required int), `baseline_error_count` (required int), `baseline_source` (required; `this_run` \| `absent` \| `prior_run:<run_id>`), `log_path` (string or null), then, appended after those five: `new_errors` (list), `dropped_entries` (list of `{entry_guid, headword}`), `baseline_eligible_count` (int or null), `eligible_count` (int or null). Raised by `flextools_parse_text(apply=true)` when the grammar did not load cleanly: the parser could not be built, this load logged errors the baseline did not, or fewer lexical forms are eligible to reach the grammar than in the baseline (which the loader does without logging anything). **There is no override**: the only way past `new_load_errors` or `eligible_forms_dropped` is a read-only `flextools_parse_text` of the same scope, which re-baselines. |
| `parser_config_failed` | **In this order**: `exit_code` (int or null -- null when the generator never returned one: it timed out or could not be started), `stderr_tail` (required string -- the last 20 lines of the combined generator output, ASCII with non-ASCII escaped, capped at 4 KiB), `log_path` (required string -- the run's `sandbox/generate-config.log`), `run_id` (string or null -- null only when generation failed before a run existed, i.e. `flextools_parse_sandbox(action="create_sandbox")`), `next_step` (list of rungs -- CP6, FR-034: the static grammar scan plus a `flextools_health` check; not part of the raw detail model, but set by every emission site). Raised by `flextools_parse_sandbox` when `GenerateHCConfig.exe` did not produce a config. Generation is judged from its output, not its exit code: a run that exits 0 without the generator's `Writing completed.` line is a failure. |
| `parse_sandbox_refused` | **In this order**: `reason` (required; `name_invalid` \| `sandbox_exists` \| `sandbox_not_found` \| `corpus_exists` \| `corpus_not_found` \| `corpus_invalid` \| `run_not_seedable` \| `insufficient_disk_space` \| `word_file_invalid` -- a closed enum, kept distinct because the remedies differ), `name` (string or null), `path` (string or null), `hint` (required string), `needed_bytes` (int or null), `free_bytes` (int or null -- these two are set only for `insufficient_disk_space`). The sandbox tool's own pre-run refusals; every one fires before a file is created. |
| `recipe_not_found` | **In this order**: `recipe_id` (required string -- the id that was asked for), `closest_matches` (list -- up to 3 nearest ids by difflib), `hint` (required string -- names `flextools_list_recipes(query=...)`). Raised by `flextools_list_recipes(recipe_id=...)` for an unknown id. |

---

## `did_you_mean` and `help` on `runtime_error`

When the execution handler diagnoses an `AttributeError` in the subprocess
output, it may attach two additional optional top-level keys to the
`runtime_error` response — **outside** the `RuntimeErrorDetail` Pydantic model
(which covers only `stderr`, `traceback`, `exit_code`, `error_type`):

| Key | Type | Description |
|---|---|---|
| `did_you_mean` | list[str] | Candidate corrected names, or `[]` when none cleared the suggestion floor. |
| `help` | string | Human-readable recovery hint. When `did_you_mean` is `[]` (no close match found), `help` always carries an explicit pointer to `flextools_get_object_api` and/or `flextools_search_by_capability` — never an empty string or vague guidance (issue #69 guarantee). |

Both keys are absent when the runner did not detect an `AttributeError`, or when
the polymorphic-cast path produced a concrete rewrite (which takes precedence).

**`did_you_mean=[]` guarantee (issue #69).** Before issue #69 was fixed, the
fuzzy-match path could surface a nonsense suggestion (e.g. `PossibilityList →
PLPL`) or emit an empty `help` string when no candidate cleared the internal
ratio floor. After #69, the floor is a shared constant (`_MIN_SUGGESTION_RATIO =
0.6`) and every no-match path explicitly sets `did_you_mean: []` plus a `help`
string that names at least one discovery tool. Callers can therefore distinguish
"we have a specific suggestion" (`len(did_you_mean) >= 1`) from "we don't know,
use discovery" (`did_you_mean == []`) without parsing `help`.

**Raw-handle aliases.** `project.LangProject`, `project.LangProj`, and
`project.LanguageProject` are mapped to `project.lp`; `project.LexDb` and
`project.LexDbOA` are mapped to `project.lexDB`. These aliases always win over
the fuzzy matcher and produce `did_you_mean: ["lp"]` / `["lexDB"]` rather than
an empty list.

---

## Project queue (`project_busy`)

Each Claude session runs its own server process, and several can reach the same
FieldWorks project at once. `run_module` therefore takes the project's turn
(one holder per project, machine-wide) and waits on LCM's named mutexes before
it probes, backs up or launches. A read gives the turn up once its project is
open and detached; a write keeps it for the whole run.

- Input `queue_timeout_seconds` (optional integer, 0-3600): the limit for the
  turn and the mutex wait together. Default 300 for read runs and 60 for write
  runs; `0` = do not wait. Separate from `timeout_seconds`, which starts only at
  launch.
- At the limit: `project_busy` (retryable; nothing executed). It is never
  `writes_committed`, not even null.
- A result that waited carries `queue`: `{waited_seconds, ahead_at_start,
  reason}`. A result that did not wait is unchanged.
- **A client that gives up WITHOUT cancelling the tool call leaves the request
  queued, and it will still run when its turn comes.** For a confirmed write that
  means the write happens later. Cancel the call to drop the request.
- A read (`run_module` with `write_enabled` false, or `flextools_grammar_health`)
  that let go of the project after opening it works on a copy read at that
  moment. If the project changed before the read finished, the result carries
  `project_changed_since_open: true` and a warning with the local time of the
  open ("This result comes from a copy of the project read at 14:32:05. The
  project has changed since then and those changes are not included. Run it
  again to see them."). **A missing field is not a promise that nothing
  changed:** it is also absent when the check could not be made, and for a read
  that did not detach and for writes. **With project sharing off, the check
  compares only the size and modification time of the project's `.fwdata`
  file: an edit that FieldWorks has made but not yet saved to that file reads as
  "unchanged".** (With sharing on it reads the shared change log, which sees an
  edit as soon as it is committed.) The same field is set for parse runs.
- A write refused with `error_type: "TurnReleasedError"` was never launched:
  the error says nothing was launched and nothing was written, and the response
  carries no `writes_committed`.
- `FLEXTOOLSMCP_PROJECT_QUEUE=off` disables the turn and the mutex wait.

## `TeardownError` on `run_module` (issue #302)

When `project.CloseProject()` fails after the script body ran, the
`run_module` failure payload has `error_type: "TeardownError"` and these
extra top-level keys:

| Key | Type | Description |
|---|---|---|
| `writes_committed` | bool or null | On a write run: `true` when the failure came from `LcmCache.Dispose` (the writing-system sync) AFTER the data save; `false` ONLY when the script never started (nothing was written); `null` for a failed save, a failure before `CloseProject()` and an unclassified failure. liblcm's SaveOnIdle can save earlier units mid-run, so a failed save does not prove that nothing was saved. On a read-only run the key is present and `null`. The `error` text states the same status. |
| `teardown_error` | object | `type`, `message`, `traceback`, `phase` (`pre_close` \| `save` \| `dispose` \| `unknown`), `writes_committed`, `abandoned_mutex` (bool), `recovery` (the retry record below, or null). |
| `next_steps` | list[str] | Always set. On a write run: do not re-run a write that was (or may have been) committed; check with a read-only query first. For an abandoned mutex: close FieldWorks/FLEx and other SIL apps; the next run clears the stale mutex itself; do not retry in a loop. |

**Abandoned writing-system mutex.** `AbandonedMutexException` from SIL's
global writing-system store (named mutex
`C:_ProgramData_SIL_WritingSystemRepository_3`, derived at runtime from
`GlobalWritingSystemRepository<T>.CurrentVersionPath(DefaultBasePath)`)
means the wait still acquired the mutex. The runner releases it and retries
the dispose once. If the retry succeeds and the failure was in the dispose
phase, nothing was lost: the run keeps its own success/failure and carries a
`teardown_warning` object (same shape as `teardown_error`) instead of a
`TeardownError`. Every run also clears a stale abandoned mutex before opening
the project and reports `stale_ws_mutex_cleared` (bool). The scan runner does
the same.

### `writes_committed` on every failed write run (issue #498 follow-up)

Every FAILED `run_module` response from a write-enabled run that reached the
subprocess carries `writes_committed` and `next_steps`: script errors
(including a nonzero `sys.exit(n)`, which names the code), reported errors,
`TeardownError`, `Timeout`, parse failures and server-side exceptions after the
runner returned. A caller told "error" after a committed write may run the
write again, so the response says what happened. A value already set by the
#302 classification is kept. A plain success does not carry the key. Read-only
runs carry no write status, except that a read-only `TeardownError` carries
`writes_committed: null` (see the #302 section). A success that carries a
`teardown_warning` (the retried dispose succeeded) DOES carry
`writes_committed` (the #302 value, normally `true`), because the key is set
from the teardown classification, not only on failures.

| `writes_committed` | Meaning | First `next_steps` entry (placed BEFORE any existing step) |
|---|---|---|
| `true` | changes made before the failure were saved | do not re-run unchanged; check with a read-only query |
| `null` | may have been saved | check with a read-only query before re-running |
| `false` | the script did not start, so nothing was written | the script did not start; safe to re-run once the cause is fixed (existing steps are kept as they are) |

A server-side exception after the runner may have been launched (set just
after the backup step, before the launch) carries this status too; it stays
`null` until the runner's commit line has been parsed. Such a failure also keeps
the runner's body, so a saved write never loses its result: `messages`,
`summary`, `result_data`, `exit_code`, `lcm_undoable_action_count`, `stderr`,
`raw_output`, `backup`, `teardown_error`, `teardown_warning` and
`writes_committed` are copied over, each normalised and serialised on its own
(a key that fails is left out and named in one `warnings` line; the info-message
cap applies when it can). The script's own `error` is kept as `raw_error`.
`status`, `success` and `error_code` are never copied: the response is still a
failure. When the runner had reported success, `error` says that the script
completed and the server failed while processing its result.

A stray status line in script output does not produce `false`. The runner prints a genuine `false` only when the
script never started, as the only status line, followed by a result block. The
server trusts `false` only when stdout holds exactly one status line AND a valid
result block; otherwise it reads `null`. `true` and `null` are unchanged.

Autosave was observed live: a write survived a hard exit about 20 s later with
no `CloseProject`. That is why a failure before the commit line is `null`, never
`false`.

A `TeardownError` is the exception to "placed BEFORE": its `next_steps` already
start with the commit step (from the #302 classification), so no second one is
added.

The value comes from one line the runner prints right after `CloseProject()`
returns or fails, before `FLExCleanup()`:
`===FLEXTOOLS_COMMIT_STATUS=== true|false|null`. The server uses the last valid
one. Before the close the runner reads LCM's `UndoableActionCount` (after the
`RefreshFromDisk` reconciliation, which can revert unsaved units):

- project never opened, or failure before the script started: `false`
  (nothing was written)
- clean close, count > 0, `HeadlessLcmUI` passed to `OpenProject`: `true`
- clean close, count 0 or unreadable, or no injected `HeadlessLcmUI`: `null`
  (a count of 0 does not prove nothing was written)
- close failed: the #302 classification: `true` for a dispose-phase failure
  (after the data save); `false` only if the script never started; `null` for a
  failed save, a failure before `CloseProject()` and anything unclassified. A
  failed save is `null`, not `false`: liblcm's SaveOnIdle (a timer that saves
  idle units) can save earlier units mid-run, so a later failure does not
  prove nothing was saved
- timeout, crash, or no status line: `null`

### Response normalising (issue #498 follow-up)

The runner's result is normalised once, before the response text is built, so
the text body and `structuredContent` stay the same object and a committed
write stays a success: containers nested deeper than 64 levels become JSON text
(the mcp SDK refuses 98 or more on Windows; other systems allow more), `NaN`/`Infinity` become `null`, and lone
surrogate characters become U+FFFD. When anything changed, one line is appended
to `warnings`. The runner also accepts `sys.exit()`/`sys.exit(0)` as normal
completion, reports non-JSON `ref` values as their `repr`, and a marker in the
runner's stdout counts only at the start of a line. (The adapter backstop is
described under "MCP result flags".)

---

## Success statuses other than `"ok"` (issue #496)

Two tools deliberately return a different `status` on a non-error result:

- `flextools_start` returns `status: "session_initialized"`. The status names
  the state change that happened (a session was configured); tests pin it
  (`test_issue318`, `test_start_envelope`), so it is not folded into `"ok"`.
- `flextools_refresh_indexes` returns `status: "partial"` when some refresh
  steps succeeded and others failed (`"ok"` when all did; see USAGE.md). A
  single `ok`/`error` value would hide which half of the refresh happened, so
  read `summary` and the per-step results.

Neither is an error envelope: no `error_code`, no `isError`. Behaviour is
unchanged.

---

## Deprecation timeline

The nested `error` object is a **transitional shape** retained during the
`tool-responses/1.0` window.

- **Today (1.0):** flat top-level keys and nested `error` object are
  emitted in parallel. Both carry identical content.
- **At tool-responses/2.0:** the nested `error` block is removed. Only the
  flat shape is emitted.

Stability promise: `error_code` strings and all existing keys are
**append-only** within a major version. Removals and renames bump the
major version and receive a CHANGELOG entry under the heading
**"Tool contract"**.

Additional deprecations under this promise (unified-recipes, still
`tool-responses/1.x` — nothing removed):

- `skeletons_from_your_sessions` (on `flextools_find_examples` success
  responses) is **deprecated**. Replacement: `recipes` rows with
  `source: "local"`. Removal: `tool-responses/2.0`.
- `flextools_list_skeletons` (tool) is a **deprecated alias** for
  `flextools_list_recipes(source="local")`. Its input (`limit`) and
  top-level keys (`count`, `limit`, `storage_path`, `skeletons`) are
  unchanged; `storage_path` now points at `recipes.jsonl`. Removal:
  `tool-responses/2.0`.

---

## Upgrade instructions

Callers currently reading `error.code` from the nested shape should migrate
to the top-level `error_code` key before `tool-responses/2.0`.

**Before (reading nested shape):**

```python
data = json.loads(response_text)
if data.get("error"):
    code = data["error"]["code"]
    msg  = data["error"]["message"]
```

**After (reading flat canonical shape):**

```python
data = json.loads(response_text)
if data.get("status") == "error":
    code = data["error_code"]
    msg  = data["message"]
```

Both forms work today. The nested `error` block disappears at
`tool-responses/2.0`.

---

## RunModuleSuccess envelope (run_module tool)

In addition to the base success keys, successful `run_module` responses may
include the following optional fields when read-only auto-discovery occurred
(issue #47). All three are `null` / absent when no auto-discovery took place.

| Key | Type | Description |
|---|---|---|
| `auto_discovered` | list[string] or null | Entity names auto-discovered on this READ-ONLY run. These entities will re-trigger the `undiscovered_entity` gate on the first WRITE run (write-gate isolation via `validated_apis` vs `auto_discovered_apis`). |
| `_inline_discovery` | object or null | Inline API docs for auto-discovered entities. Same compact shape as the `_inline_discovery` key present in `undiscovered_entity` and `api_discovery_required` rejection payloads. Leading underscore is intentional: consistent with `_inline_discovery` and `_assistance` reject-payload keys that clients already parse. |
| `discovery_note` | string or null | Advisory note explaining write-gate re-trigger semantics for the auto-discovered entities. |

These fields are defined in `RunModuleSuccess` (`response_models.py`) with
aliases matching the key strings above. The `_inline_discovery` alias uses the
`KEY_INLINE_DISCOVERY = "_inline_discovery"` constant from `response_keys.py`.

> **Note:** a server restart resets the session's API-discovery state
> (`discovered_apis` is in-memory only), so a write that passed the
> `api_discovery_required` gate before the restart is rejected after it until
> the entities are discovered again. This is expected behaviour, not a
> regression — re-call `flextools_get_object_api` for the entities you need
> (the rejection's `_inline_discovery` payload already inlines their shapes),
> or start a new session.

### UoW mode flags (issue #153)

Every executed `run_module` response whose runner reached the OpenProject-time
capability probe also carries:

| Key | Type | Description |
|---|---|---|
| `undoable` | bool | The `OpenProject(undoable=...)` mode the runner actually chose after probing `flexicon.CAPABILITIES` for `"per-operation-uow"`. |
| `timestamps_updated` | bool | Whether DateModified stamping is active for mutations in this session. Same value as `undoable` today (stamping rides the undoable path). |

Under the declared `pyflexicon` floor both are `true`. A `false` value means
an unsupported install silently would have degraded to the legacy
non-undoable session envelope; the flags (and a `report.Warning`) make that
defence-in-depth fallback visible instead of silent. Absent only when the
subprocess never reached the probe (e.g. failed before OpenProject setup).

---

## Read-only casting severity downgrade (`run_module`, issue #40 B-1)

**Contract change:** `casting_issues_detected` no longer fires on every
READ-ONLY run that has a casting issue. The casting gate's per-issue
`severity` field (already present in `casting_issues[*].severity` before
this change) is now consulted at the reject decision:

- **WRITE-enabled runs (`write_enabled=true`):** unchanged. Any casting
  issue, at any severity, still hard-rejects with `casting_issues_detected`.
- **READ-ONLY runs (`write_enabled=false`):**
  - If **any** issue is `severity: "error"` (a known-pattern hit from
    `KNOWN_CASTING_PATTERNS`, or a genuine attribute typo merged in from
    `detect_interface_attribute_typos`), the run still hard-rejects exactly
    as before.
  - If **every** issue is `severity: "warning"` (found only via the
    index-derived `casting_index` lookup, with no corroborating known
    pattern), the run **no longer rejects**. It proceeds, and the issues are
    surfaced instead as non-blocking advisories in the success response's
    `warnings` (list[string]) field, each formatted as
    `"[casting] N polymorphic property access issue(s) were detected but did
    NOT block this READ-ONLY run..."` followed by one `"  line L: property --
    fix"` line per issue (capped at 10).

Rationale: a read-only script that guesses a required cast wrong raises a
`TypeError` at runtime -- costing one iteration, with no risk of data
corruption. The `"warning"` severity tier is exactly the low-confidence path.
Forcing a hard preflight reject for that tier was disproportionate to the
risk and was the single largest source of false preflight rejections
observed in practice.

As of this branch, issue #97 Bug 1 (the `fix` string used to confidently
name a single, sometimes-wrong interface even when the underlying pick was
genuinely ambiguous) is repaired -- `fix` no longer picks `defined_on[0]`
unconditionally. It is instead built from a three-way outcome, matching
whether the same candidate set could be resolved to one definite interface:

- **Resolved** -- exactly one interface can be determined (from
  `available_on`, the casting index, or a receiver-name tie-break): `fix` is
  `"Cast {obj} to {interface}"`, naming the identical interface reported in
  the issue's `cast_interface` field.
- **Ambiguous** -- multiple candidate interfaces remain and none can be
  singled out: `fix` names the candidate set (or, above a display cap,
  states the count without listing them) and explicitly flags that no
  single one is a confident pick. `cast_interface` is `null` in this case --
  `fix` and `cast_interface` never disagree.
- **No usable candidate** -- no I-prefixed interface is available at all:
  `fix` degrades to a generic "concrete type" placeholder rather than
  ever raising an `IndexError` or naming a definite target with no
  evidence.

(Note: issue #97 itself tracks more than this one bug and is **not**
closed -- only Bug 1, the `fix`-string construction described above, is
repaired here.)

This downgrade is **gate-local to the casting gate's warning tier only**.
No other preflight gate is affected: `unprotected_writes`,
`hvo_literal_write_risk`, `reflection_bypass_detected`, `nested_unit_of_work`, `deprecated_member`, and `atomic_property_iteration` all continue to
hard-reject exactly as before, on both read-only and write-enabled runs, at
every severity they detect. Detection and reporting for the casting gate
itself are also unaffected -- `casting_issues`, `rewrite`, and
`imports_needed` are computed identically regardless of whether the run
ultimately rejects or proceeds with a warning.

---

## `report.Error` => `success: false`, and the audit-findings convention (`run_module`, issue #317)

The `success` flag on a `flextools_run_module` result envelope is derived
from what the script itself reported, not only from whether it raised (see
CP1, issue #92). Concretely:

- **Any** `report.Error()` call demotes the run to a failure:
  `result["success"] = False`, `result["error_type"] = "ReportedError"`,
  and `result["error"] = "Operation reported N error(s) via
  report.Error(); see messages for details."`
- `report.Warning()` and `report.Info()` never affect `success`. Their
  messages still appear in `messages` and are counted in
  `summary.warning_count` / `summary.info_count`.

**Recipe convention (issue #317):** read-only audit recipes must report
data findings via `report.Warning`, never `report.Error`. An audit that
finds 254 disallowed characters and reports them as errors returns
`success: false`, which weaker models read as "my call broke" even though
the run completed exactly as intended. `report.Error` is reserved for
validation failures and failed runs (e.g. a required input not found, a
script that caught its own exception partway through). Recipe examples of
the convention:

- `recipe_library/morpheme-character-check.py` -- read-only audit;
  findings are `report.Warning` (fixed in #317).
- `recipe_library/publication-readiness-check.py`,
  `case-duplicate-entries.py`, `text-interlinear-walk.py` -- audit
  findings already use `report.Warning`.
- `recipe_library/phoneme-feature-uniqueness.py` -- validation recipe
  ("Validate phoneme inventory has no duplicates"); duplicate feature
  bundles stay `report.Error`.

---

## Parser diagnostic-level result fields (`flextools_try_word`, `flextools_parse_status`)

`flextools_try_word`'s `explain` and `restricted` levels, and
`flextools_parse_status`'s `result_summary`, carry additional success
fields reporting outcome, not only trace availability. Additive only --
this did **not** add an error code and did **not** move the count above
(`:69`); `tool-responses/1.0` is unchanged, following the same
additive-optional pattern as `update_notice` / `workspace_notice` /
`diagnostic_report` / `inherited_from` below.

**`flextools_try_word`, per level:**

| Level | Fields | Notes |
|---|---|---|
| `plain` | `parsed` (bool), `analysis_count` (int) | unchanged |
| `explain` | `parsed` (bool), `analysis_count` (int) | derived from the trace document's own `<Analysis>` children -- identical to, not an approximation of, `ParseWord`'s own count |
| `restricted` | `hypothesis_held` (bool), `restricted_analysis_count` (int) | **never** `parsed`/`analysis_count` -- a restricted trace answers "does my restriction still admit an analysis," never "does this word parse at all," and those names are reserved for the unrestricted question -- the keys are absent from the object entirely, never present and set to false |

**The `parse_error` case (`explain` / `restricted` only).** If HermitCrab's
own tracing failed, the trace document carries `<Error>` instead of any
`<Analysis>`; the same applies if the trace document has no `Root` at all
and so cannot be inspected for either. The response then reports
`parse_error` (a message string) and emits **neither** of the pair above --
a zero-`<Analysis>` document does not distinguish "no analysis" from "the
parse itself errored," so neither field would be honest. `parse_error`
**replaces** both pairs rather than joining them: the object carries
`parse_error` alone, never alongside an absent-but-implied `parsed` or
`hypothesis_held`. `trace_available`/`trace_path` are still reported if a
trace file was written before the error. This is a deliberate asymmetry
with `plain`, where the underlying exception propagates and the request
fails outright instead of succeeding with a `parse_error` field.

**`flextools_parse_status`, `result_summary`:**

| Field | Counts |
|---|---|
| `parsed` | entries carrying a `parsed` key (`plain`/`explain`) where it is `true` -- never incremented for `restricted` entries, which do not carry this key |
| `hypotheses_held` | `restricted` entries whose `hypothesis_held` is `true` |

One integer is not allowed to stand for two different questions: a batch of
`restricted` runs previously reported `result_summary.parsed: 0`
unconditionally, indistinguishable from every word failing to parse. A
`parse_error` entry counts toward neither `parsed` nor `hypotheses_held` --
it answers neither question.

---

## Instance attributes (`get_object_api`, issue #256)

Flexicon entities may carry **`instance_attributes`**: fields assigned on
``self`` during lifecycle methods (for ``FLExProject``, ``lp`` and ``lexDB``
are set in ``OpenProject()``, not via ``@property`` Operations facades).
These appear as an **additive optional** top-level array on successful
``flextools_get_object_api`` responses when the indexed entity defines them.

| Key | Location | Type | Description |
|---|---|---|---|
| `instance_attributes` | top-level | array | Lifecycle-assigned handles on the project instance (distinct from Operations `@property` shorthands in `properties`). |
| `name` | per item | string | Attribute name on the live instance (e.g. `lp`, `lexDB`). |
| `type` | per item | string | Best-effort LCM/Python type label (curated where needed, e.g. `ILexDb`). |
| `kind` | per item | string | Always `instance_attr` for this array. |
| `access_path` | per item | string | Runtime access path (e.g. `project.lp`). |
| `defined_in` | per item | string | Method where the assignment occurs (e.g. `OpenProject`). |

Like `access_path` and `inherited_from`, these fields did **not** bump the
contract version.

---

## Inherited member fields (`get_object_api`, `resolve_property`)

`get_object_api` and `resolve_property` responses may carry additional
optional fields when the target entity has ancestors in its `interfaces`
closure (issue #86, inheritance-resolution CP2): `inherited_from` is emitted
by both tools, while `total_properties_including_inherited` and
`total_methods_including_inherited` are produced by `paginate_entity()` and
so appear on `get_object_api` responses only. Like `update_notice` and
`workspace_notice`, these are **additive optional fields** -- adding them did
**not** bump the contract version, continuing the same additive-optional
pattern already established by `auto_discovered`, `diagnostic_report`,
`update_notice`, and `workspace_notice`.

| Key | Location | Type | Description |
|---|---|---|---|
| `inherited_from` | per property/method item | string or absent | Name of the ancestor interface the member was merged in from. Absent (not `null`) on members the entity declares itself. Own members always shadow an ancestor member of the same name ("child wins" -- no entity ever emits two entries for the same name). |
| `total_properties_including_inherited` | top-level | integer | Combined count of own-declared **and** merged-inherited properties. `total_properties` is unchanged and stays byte-identical to today's own-only count; this is a new, separate key, not a redefinition. |
| `total_methods_including_inherited` | top-level | integer | Combined count of own-declared **and** merged-inherited methods. `total_methods` is unchanged and stays byte-identical to today's own-only count; this is a new, separate key, not a redefinition. |

**Scope (issue #86, CP2).** Only `I*` interface entities receive the merge.
Class-side ancestor merging is **not** covered by these fields -- class
hierarchies have real semantic overrides (a subclass narrowing
`can_write: true` to `false`, for example) that need a policy decision before
they can be merged safely, and that policy is tracked separately from this
change.

**`summary_only` treatment.** `inherited_from` survives `summary_only`
truncation the same way `casting_notes` does -- it is cheap (one short string
per row) and lets a caller distinguish own-vs-inherited members with a single
`.get("inherited_from")` check without requesting the full (non-summary)
response.

Built by `collect_inherited_members()`, merged into the `properties` /
`methods` candidate lists in `paginate_entity()` (`api.py:575`) before the
existing pagination and `summary_only` logic runs, so filtering, totals,
slicing, and the casting-index join stay consistent with the merged view
rather than the own-only one.

---

## `diagnostic_report` advisory block (run_module tool)

Successful `run_module` responses may additionally carry a `diagnostic_report`
advisory block. It is an **additive optional field** on `RunModuleSuccess`
(diagnostic-report feature, CP3; spec `specs/_archive/diagnostic-report/spec.md` §6.5,
§10). Adding it did **not** bump the contract version — it follows the same
additive-optional pattern as the `auto_discovered` / `_inline_discovery` /
`discovery_note` fields above (resolved question Q5).

| Key | Type | Description |
|---|---|---|
| `diagnostic_report` | object or null | Present only when this success close *resolves* an earlier same-turn reportable failure and the underlying failure signature has not been dedupe-suppressed. `null` / absent otherwise. |

**When it fires.** The block is attached at the run_module **success close**
(`outcome == "ok"`) when the *same turn* earlier contained a reportable failure
(spec §6.1 — a `runtime_fail`, an `invalid_api_chain`, or a recurring
`casting_issues_detected`) that this success appears to have worked around
(spec §6.2). It fires at most **once per distinct failure signature** (spec
§6.3–6.4); a signature the user marked "don't ask again" is suppressed across
restarts.

> **v1 limitation (accepted).** Because the advisory lives only on
> `RunModuleSuccess`, a turn that fails reportably and is then *abandoned*
> (no same-turn `ok` close) is never auto-offered. Recovery is the explicit
> `flextools_prepare_report` tool. Tracked in
> [issue #72](https://github.com/MattGyverLee/FlexToolsMCP/issues/72); see
> SPEC.md §6.5/§10.

**Shape.** When present, the object carries these keys (this is an advisory
surface, not an `extra="forbid"` detail model — treat the list as descriptive,
not exhaustive, and forward-compatible):

| Key | Type | Description |
|---|---|---|
| `signature` | string | Stable, code-independent hash of the underlying inconsistency (spec §6.3). Keyed on `(exception-class, normalized failing symbol)` / offending chain / casting signature — **never** on `code_sha256`. The dedupe/"don't ask again" identity. |
| `title` | string | Suggested issue/email title, e.g. `"[auto-report] PolymorphicAttributeError: <intent>"`. |
| `summary` | string | Short human-readable outcome/error/intent summary. |
| `report_path` | string | Absolute path to the local report file the MCP wrote (`~/.flextoolsmcp/reports/report_<ts>.md`). Writing it transmits nothing. |
| `transports` | object | Prepared transport **strings only** (see below). |
| `likely_contains_lexical_data` | boolean | Code-**shape** sensitivity flag (spec §9, Q4): true when the slice's code shape suggests lexical data (glosses/definitions/headwords) reaches `report.Info`. Drives only the email-vs-GitHub *framing* Claude presents — never the local file's fidelity and never the send decision. Detected from code shape, never from content. |
| `error_code` | string | The anchor failure's `error_code` (may be empty). |

The `transports` object carries three prepared artifacts plus an availability
flag:

| Key | Type | Description |
|---|---|---|
| `gh_available` | boolean | Whether a `gh` executable is on PATH (informs whether Claude should *prefer* the `gh` option). |
| `gh` | object | `{"argv": [...], "display": "<shell string>"}` — the exact `gh issue create ... --body-file <report> --label auto-report` argv. |
| `github_url` | object | `{"url", "body_text", "body_bytes", "url_bytes"}` — prefilled "new issue" URL; body is a short summary capped at ~8 KB. |
| `mailto` | object | `{"uri", "body_text", "body_bytes"}` — `mailto:` URI with a short body; the full-fidelity payload is the local report file the user attaches. |

**Hard guarantee — the MCP never transmits.** Every string in `transports` is
*built, never invoked*. No `run_module` / diagnostic-report code path spawns
`gh`, opens a browser, sends mail, or opens a socket — this is enforced
structurally by a static AST scan and a dynamic monkeypatch test (spec §8.1/§12;
`tests/test_diagnostic_no_transmission.py`). A human must take any send action.

The field is defined in `RunModuleSuccess` (`response_models.py`) with alias
`KEY_DIAGNOSTIC_REPORT = "diagnostic_report"` (`response_keys.py`). The block is
built by `build_advisory_for_success_close()` in
`handlers/diagnostic_report.py`.

---

## `update_notice` advisory block

Success responses may carry an optional top-level `update_notice` block when a
newer `flextools-mcp` release is known to be available on PyPI (issue #79). It
is an **additive optional field** — adding it did **not** bump the contract
version, following the same additive-optional pattern as `diagnostic_report`
and the `auto_discovered` / `_inline_discovery` fields. It is absent when no
update is known, when the user has opted out
(`FLEXTOOLSMCP_NO_UPDATE_CHECK=1`), for source/dev installs, and after it has
already been emitted once in the current server process.

| Key | Type | Description |
|---|---|---|
| `installed` | string | The currently running `flextools-mcp` version. |
| `latest` | string | The newest version seen on PyPI (from a ~24h-cached check). |
| `update_available` | boolean | Always `true` when the block is present. |
| `message` | string | Human-readable summary for the assistant to relay. |
| `upgrade_commands` | object | `{uvx, uv_tool, pip}` — the upgrade command for each install method (users are on mixed methods and the server can't reliably detect which). |

**Behavior guarantees.** The version check is cached in
`~/.flextoolsmcp/update-check.json` and the network is contacted at most once
per ~24h on a background daemon thread — the tool-call path only *reads* the
cache and never blocks on the network. Any failure (offline, timeout, malformed
response, corrupt cache, unresolvable home) fails open to *no notice* and never
raises into the op path. The block is emitted at most once per process.

Built by `get_update_notice()` in `flextoolsmcp/update_check.py`, attached in
`build_response_with_context()`.

---

## `workspace_notice` advisory block

Success responses may carry an optional top-level `workspace_notice` block when
the server's working directory is inside a source checkout of FlexToolsMCP or of
one of the libraries it documents (LibLCM, Flexicon, FlexLibs, FLExTools,
FieldWorks). Like `update_notice` it is an **additive optional field** and did
**not** bump the contract version.

Why it exists: users who find the project on GitHub often clone it and open that
clone as their workspace. The assistant then answers FLEx questions by *reading
the repository* — grepping the bundled index, opening templates, walking
`specs/`, or parsing LCM model XML / `.fwdata` directly — instead of calling the
`flextools_*` tools that serve the same data already parsed. Installing from PyPI
makes this less likely but not impossible: the checkout can still be the working
directory while the code runs from `site-packages` or a `uvx` cache.

| Key | Type | Description |
|---|---|---|
| `detected_repo` | string | Signature key of the matched checkout (e.g. `flextools-mcp`, `liblcm`). |
| `repo_root` | string | Absolute path of the checkout root that matched. |
| `cwd` | string | The resolved working directory that triggered the check. |
| `running_from_this_checkout` | boolean | `true` when the executing package also lives in that checkout (a maintainer's source/editable install) rather than being an unrelated clone. |
| `message` | string | Human-readable summary for the assistant to relay, including the suggested move to an empty folder. |
| `suggested_workspace` | string | A concrete empty-folder path to offer (`~/flex-scripts`). |
| `assistant_directive` | array of strings | Explicit do-not-read instructions plus the tool to call instead. |
| `opt_out_env_var` | string | Always `FLEXTOOLSMCP_NO_WORKSPACE_CHECK`. |

**Behavior guarantees.** Detection is a bounded walk up from cwd (at most
`MAX_ANCESTOR_DEPTH` = 6 ancestors) doing `exists()` probes for two markers per
repo — no file reads, no network. Two markers are required so an ordinary folder
that merely contains a `pyproject.toml` or a `flexicon/` directory does not trip
it. Any failure (unresolvable cwd, permission error) fails open to *no notice*
and never raises into the op path. Setting
`FLEXTOOLSMCP_NO_WORKSPACE_CHECK=1` disables the feature entirely — the escape
hatch for maintainers who legitimately work inside the repo.

**Emission points.** On the response envelope the block is emitted at most once
per process, matching `update_notice`. Two surfaces report it *every* time
instead, because both are moments where the setup can still be changed:

- `flextools_start` — adds a `WORKSPACE: …` line to `warnings` and the full
  block as `workspace_notice`.
- `flextools_health` — adds the same `WORKSPACE: …` line to `warnings`.

Built by `get_workspace_notice()` in `flextoolsmcp/workspace_check.py`.

---

## `project_adopted_notice` advisory block

Success and error responses may carry an optional top-level
`project_adopted_notice` block when a tool call **re-points** the session
project from one already-set name to another (issue #174; deferred from #168
ruling R6). It is an **additive optional field** and did **not** bump the
contract version.

| Key | Type | Description |
|---|---|---|
| `previous_project` | string | Session project name before this call adopted a new one. |
| `project` | string | Canonical project name now stored on the session. |
| `message` | string | Human-readable summary naming both projects and stating that unqualified calls target the new project until changed again. |

**Behavior guarantees.** Emitted only when the session already had a non-empty
`project_name` and this call's resolved `project_name` differs — first adoption
from an empty session is silent. The block is queued on adoption and consumed
into **one** response envelope (success or error) for that call; it is not
repeated on later calls. Write gating is unchanged: this is advisory only.

Built by `adopt_resolved_project()` in `flextoolsmcp/project_adoption.py`,
attached in `response_utils.build_response_with_context()` and
`response_utils.error_response()`.

---

## Recipe keys (unified-recipes)

Additive only — no old key or tool was removed. All keys below are
optional top-level success keys (absent when not applicable), following
the same additive-optional pattern as `update_notice` /
`workspace_notice` / `diagnostic_report` / `inherited_from`. Adding them
did **not** bump the contract version.

| Key | Type | Tools | Meaning |
|---|---|---|---|
| `recipes` | list | `flextools_search_by_capability`, `flextools_find_examples`, `flextools_list_recipes` | Ranked recipe rows (0..3 on search; bounded by `max_results` on find_examples). Full recipe (has `code`) vs compact row (no `code`) per-tool rules below. |
| `recipes_count` | int | `flextools_search_by_capability`, `flextools_find_examples`, `flextools_list_recipes` | `len(recipes)` |
| `recipes_ambiguous` | bool | `flextools_search_by_capability` | `true` when `recipes` is non-empty and there is no clear winner (includes object-only queries such as "entry") |
| `recipes_hint` | string | `flextools_search_by_capability` | Present only when `recipes_ambiguous` is `true`. Example: `"Several recipes match; refine the query or fetch one with flextools_list_recipes(recipe_id=...)"` |
| `recipe` | object | `flextools_list_recipes(recipe_id=...)` | The single full recipe requested |
| `recommended_recipe` | object | `flextools_search_by_capability` | Issue #335. Present only when one **library** (shipped) recipe clearly wins the query (never a read-only recipe for a query with a write verb such as delete, merge or set); emitted right after `query`, ahead of `results`. `{"id", "intent", "params", "requires_write", "how_to_run"}` -- `params` are compact `{name, default, description}` rows, `how_to_run` is one sentence (fetch with `flextools_list_recipes(recipe_id=...)`, edit only PARAMS, run with `source="existing"`; write recipes add the dry-run step). Never carries `code`. |
| `closest_recipes` | list | `flextools_run_module` (error responses) | Issue #335. Up to 3 `{"id", "intent", "requires_write", "score"}` library rows, nearest the run's `user_intent` (or its code when no intent was given). Present on `partial_module_structure` and `casting_issues_detected` rejects and on the 2nd consecutive failure with the same `user_intent` (`project_locked`, `confirmation_required` and `server_state_error` neither count nor break that streak). A recipe the submitted code is already from is left out. The same response appends a `"closest recipes: ..."` line to `next_steps` (a list gains an item; a string `next_steps` gains a line); the nested legacy `error` object gets the same `next_steps` line and `closest_recipes`. |
| `recipe_hint` | object | `flextools_run_module` (executed runs, success or runtime failure) | Issue #335. Non-blocking. Present when `user_intent` clearly matches a library recipe and the submitted code is not from it (fewer than 60% of the recipe's non-PARAMS lines present). `{"id", "intent", "requires_write", "how_to_run", "message"}`. |
| `deprecation` | object | `flextools_find_examples`, `flextools_list_skeletons` | Deprecation advisory; shape below |
| `skeletons_from_your_sessions` | list | `flextools_find_examples` | **Deprecated** legacy rows derived from local recipes (see data-model section 5). Still emitted when non-empty. Replacement: `recipes` rows with `source: "local"`. Removal: `tool-responses/2.0` |

Key registry: `KEY_RECIPES = "recipes"`, `KEY_RECIPES_COUNT =
"recipes_count"`, `KEY_RECIPE = "recipe"`, `KEY_RECIPES_AMBIGUOUS =
"recipes_ambiguous"`, `KEY_RECIPES_HINT = "recipes_hint"`,
`KEY_RECOMMENDED_RECIPE = "recommended_recipe"`, `KEY_CLOSEST_RECIPES =
"closest_recipes"`, `KEY_RECIPE_HINT = "recipe_hint"`, `KEY_DEPRECATION
= "deprecation"`, `KEY_SKELETONS_FROM_YOUR_SESSIONS =
"skeletons_from_your_sessions"` (`server/response_keys.py`).

**`flextools_search_by_capability`.** `recipes` holds 0..3 rows, ranked.
`recipes[0]` is a **full recipe** (has `code`) only for a clear winner;
otherwise all rows are **compact** (no `code`). If the winner is the
recipe already attached at `results[0].recipe`, `recipes[0]` is compact
and adds `code_at: "results[0].recipe"`. Always present; `[]` when
nothing scores. `results[0].recipe`, `worked_examples` /
`worked_examples_count`, and every other existing key are unchanged.

**SC-005 at-most-one-code-body invariant.** Across `results[0].recipe`
and `recipes`, a response carries **at most one `code` body**.
`recommended_recipe` never carries `code`, so it does not count.

**`flextools_find_examples`.** `recipes` keeps its current shipped
entries (same shape as today); matching **local** recipes are appended
as compact rows with `source: "local"`, filtered by the same
`object_type` / `operation_type` rules (shipped rows first; length still
bounded by `max_results`). `recipes_count` is updated to match. When
`skeletons_from_your_sessions` is present, the response also carries:

```json
{"deprecated": "skeletons_from_your_sessions",
 "replacement": "recipes (source=\"local\")",
 "removal": "tool-responses/2.0"}
```

**`flextools_list_recipes`.** Success without `recipe_id`:

```json
{"recipes": ["<compact row>", "..."], "recipes_count": 12, "total": 40,
 "source": "all", "storage_path": "C:\\Users\\...\\.flextoolsmcp\\recipes.jsonl"}
```

Success with `recipe_id`:

```json
{"recipe": "<full recipe>"}
```

An unknown `recipe_id` raises `recipe_not_found` — see the error-code
table (detail fields **in this order**: `recipe_id` (required string —
the id that was asked for), `closest_matches` (list — up to 3 nearest
ids by difflib), `hint` (required string — names
`flextools_list_recipes(query=...)`)). Golden fixture:
`tests/golden/responses/recipe_not_found.json`. The error-code count
text ("one of the 50 codes") already includes it.

**`flextools_list_skeletons` (deprecated alias).** Input (`limit`) and
top-level keys (`count`, `limit`, `storage_path`, `skeletons`) are
unchanged. It adds a top-level `deprecation`:

```json
{"deprecated": "flextools_list_skeletons",
 "replacement": "flextools_list_recipes(source=\"local\")",
 "removal": "tool-responses/2.0"}
```

---

## MCP-tool keys on `flextools_search_by_capability` (issue #312)

Additive optional top-level success keys (absent when not applicable);
adding them did **not** bump the contract version. They exist because MCP
tools such as `flextools_try_word` are not Flexicon/LibLCM members, so a
query like `"try_word method"` or `"ParserOperations.TryWord"` found no API
rows and models invented a method instead of calling the tool.

| Key | Type | Meaning |
|---|---|---|
| `mcp_tools` | list | Up to 3 MCP tools matching the query, best first. Row: `{"tool", "summary", "note"}` -- `summary` is the first line of the tool description (leading `[TAG]` kept); `note` says to call the tool directly, not import it in `run_module` code. Present only when at least one tool matches. |
| `zero_result_fallback` | object | Present only when `results` is empty. `{"message", "mcp_tools", "recipes_hint"}` -- `mcp_tools` lists every non-deprecated tool as `{"tool", "summary"}`; `recipes_hint` points at `flextools_list_recipes`. The top-level `recipes` key is still emitted as usual. |

Key registry: `KEY_MCP_TOOLS = "mcp_tools"`, `KEY_ZERO_RESULT_FALLBACK =
"zero_result_fallback"` (`server/response_keys.py`). Matching lives in
`server/tool_search.py`; `flextools_search_by_capability` itself and the
deprecated `flextools_list_skeletons` are never listed.

---

## Source of truth

The models that enforce this contract are in:

- `src/flextoolsmcp/server/response_models.py` -- Pydantic envelope and detail models
- `src/flextoolsmcp/response_utils.py` -- `CONTRACT_VERSION`, `error_response()`, `build_response_with_context()`
