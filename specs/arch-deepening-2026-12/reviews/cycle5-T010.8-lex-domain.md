# Cycle 5 T010.8: item 1a domain review (lex-domain)

lex-domain has no Write tool, so the main session wrote this file from its returned report body. lex-domain read the gate code in execution.py and did not open the patch. It did not verify the test fixture code: its Q3 answer rests on LCM ownership knowledge, not on the fixture.

**Verdict:** PASS on Q1-Q3. Q4 raises wording concerns, none of them blocking.

## Q1: are the four risks real LCM/FLEx hazards? PASS for all four

**Nested unit of work.** Real. LCM's UndoableUnitOfWorkHelper and NonUndoableUnitOfWorkHelper throw when a unit of work is already open. A throw mid-write can leave a half-applied change set that gets rolled back, or worse, partially committed. Rejecting on write runs is right. Read-only runs open no unit of work, so skipping the gate there is correct.

**HVO literals.** Real. An HVO is a session-local cache id and is not stable across a reopen, so a hard-coded number silently points at a different object, or at none. Reject on write runs. On read-only runs, pass with a note: a stale id there only gives wrong output, not corruption.

**Raw AddCustomField.** Real. It bypasses flexicon's schema guards and changes the project's metadata cache. That is effectively a schema change: it can create duplicate or conflicting fields and is hard to undo. Reject on write runs. On read-only runs it is mostly inert, so pass with a note.

**Unsafe GetAll idioms.** Real but low severity. The typical cases are changing a collection while iterating over it, and treating a lazy or live collection as a plain list. The hazard is mainly skipped items, not data corruption.

The write-reject / read-pass-with-note split for Gates 14 and 15 is right.

## Q2: is advisory-only right for Gate 16? PASS

The detector is heuristic and is silent in flexicon mode, so false positives are plausible. Blocking on a heuristic would teach users to bypass the gate. Keep the gate silent when it finds nothing.

## Q3: is the seed-by-GUID-and-delete fixture sound? PASS, with caveats

Tracking by GUID is correct: the HVO changes across a reopen, and the GUID is FLEx's durable identity.

Deleting the LexEntry cascades. The entry owns its senses, its MorphoSyntaxAnalyses, its LexemeForm and its allomorphs, and the sense's MSA reference points at an MSA the entry owns. Deletion goes through DeleteObjectBasic, so the sense and any MSA created for it are removed with the entry.

Caveats:
- Run the delete inside a unit of work.
- Run it in `finally` or teardown, so a failed test still cleans up.
- After the reopen, look the entry up by GUID, not by a cached HVO.
- Optionally, assert that the GUID no longer resolves, to prove the cleanup.
- Create no shared list items in the fixture (for example a new POS). The entry does not own those, so they would survive the delete.

## Q4: user-facing wording (non-blocking)

| Current text | Suggested replacement |
|---|---|
| "[hvo stability] integer literal passed to an hvo-accepting parameter" | "A hard-coded object ID number was used. These numbers change between sessions, so the script could edit the wrong item. Look the item up by GUID or by search instead." |
| "raw IFwMetaDataCacheManaged.AddCustomField bypasses flexicon schema guards (issue #70)" | "This adds a custom field directly to the project's data structure, skipping safety checks. Use the supported custom-field operation instead." |
| "[GetAll() container contract]" | "Looping over all entries this way may skip or repeat items." |
| "a write-enabled run would be rejected" | No change. It is plain and good. |

Gate names such as `nested_unit_of_work` are fine as machine IDs. The human-facing text should say something like "this change is wrapped in a second undo step, which FieldWorks does not allow". lex-domain did not review the Gate 13 message text.

**Main-session note:** validate-only reuses the real run's messages, so these strings were not introduced by 1a. Rewording them is a follow-up that touches both paths. It is out of 1a's scope, because the parity test asserts identical verdicts, not identical text.
