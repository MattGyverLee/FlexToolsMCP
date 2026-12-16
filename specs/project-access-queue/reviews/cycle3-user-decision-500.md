# User decision: #500 on main (2026-12-15)

Asked: "If the live tests and reviews pass, may I put just those two commits on main
ahead of the queue work?"
Answer, exact words: "sure, 500 to main"

Scope of the approval: the two #500 commits (T080 detach, T087 changed-project warning)
only, and only once the cycle 3 live tests and both reviews pass. Nothing else on this
branch is approved for main. If the fix grows beyond what was described (for example the
commit-log safeguard, or a filing check), tell the user what was added before pushing.
