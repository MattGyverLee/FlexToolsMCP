# FLExTools MCP

An MCP server that helps AI assistants write and run FLExTools modules against FieldWorks projects. This glossary fixes the words used for the things it checks, runs, and reports.

## Running modules

**FLExTools module**:
A user's Python script that the server runs against a FieldWorks project.
_Avoid_: macro, snippet (for the whole script)

**Write run**:
A run of a FLExTools module that is allowed to change the project.
_Avoid_: live run, commit run

**Read-only run**:
A run of a FLExTools module that may read the project but not change it.
_Avoid_: safe run

**Validate-only run**:
A request that runs preflight on a FLExTools module and reports every gate's outcome, without executing the module or changing the session.
_Avoid_: dry run (a dry run executes the module)

## Preflight

**Preflight**:
The static analysis of a FLExTools module that happens before it is allowed to run.
_Avoid_: pre-check, lint

**Gate**:
One preflight rule. Its outcome for a given module is pass, warn, or reject, and the outcome can differ between a write run and a read-only run.
_Avoid_: check, rule, validator

**False pass**:
A validate-only run reports a gate as passing where the real run would reject the module.
_Avoid_: missed gate

**False failure**:
A validate-only run reports a gate as failing where the real run would let the module run.
_Avoid_: spurious reject

**Gate order**:
The one order in which preflight applies its gates. It decides which rejection a user sees when a module fails several gates.

**Auto-fix**:
A correction preflight makes to a FLExTools module before a read-only run, such as adding a missing cast. Preflight then checks the corrected module again from the first gate.
_Avoid_: auto-correct, patch (for the user-facing idea)

## Indexes

**API index**:
The searchable documentation extracted from one library at one version.
_Avoid_: cache, dump

**Derived index**:
An index built from the LibLCM API index rather than from source: the navigation graph, the casting index, and the reverse mapping.

**Index refresh**:
Regenerating the API indexes and derived indexes from the installed libraries.
_Avoid_: rebuild, reindex

## Tool responses

**Response envelope**:
The fixed outer shape every tool response has: contract version, status, and on failure an error.
_Avoid_: wrapper, payload

## Parsing

**Wordform**:
A word as it appears in text, which is the unit the parser analyses.
_Avoid_: token, word string

**Same wordform**:
Two wordforms are the same when they match after Unicode NFC normalization and trimming surrounding whitespace. Internal spaces still count.
_Avoid_: equal word, matching token
