"""Fast parse-regression checks on top of the PanGloss HermitCrab engine.

PanGloss is an OPTIONAL, separately downloaded binary (``python -m
flextoolsmcp.regress fetch``). Nothing here imports it, FieldWorks or pythonnet:
the project is read from its ``.fwdata`` file and every result is plain data, so
the whole loop is deterministic code with no model tokens.

Layout: ``pangloss`` (locate / fetch / run), ``corpus`` (words out of a project),
``results`` (load + store batch results), ``gold`` (the must-parse list),
``diff`` (baseline vs candidate verdict), ``cli`` (``python -m flextoolsmcp.regress``).
"""
