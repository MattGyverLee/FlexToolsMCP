# Cycle 4: lex-domain check of #500 wording and refusals

Saved by the main session from lex-domain's returned text (condensed). Source only.

**No change needed before main.**

1. PROJECT_CHANGED_WARNING: accept; can wait: for a single word checked during a batch, say
   the other run is probably a batch ("for example a batch").
2. Filing refusal: accept. preflight() at setup gives the existing parser_engine_mismatch
   detail. Once is enough: the filing worker opens fresh, and a switch during filing was
   already possible. Can wait: re-run preflight at each gate pass. Hint text not seen by
   lex-domain; checked by the main session.
3. CommitLogFilling: accept; can wait: "wait a minute" is odd. Suggested: "Results so far
   are kept. Start the run again; it will pick up the latest project."
4. Custom fields: CONFIRMED from source, if the claim says "detached and Master released".
   The next opener or the writer's Commit takes Master (SharedXML 102-106, 420) and saves
   the field (478). The worker's close only removes its peer entry (127-198). Caveats: a
   full log makes a non-Master writer throw (453-454); an undetached worker stays Master.
