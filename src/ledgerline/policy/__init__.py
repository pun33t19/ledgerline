"""Policy: is this particular tool call acceptable? (Phase 5, ADR-011, ADR-012)

Runs after the pin check. A detector turns the call's arguments into findings,
and Cedar rules decide from those findings and the session's taint, never from
raw argument values.
"""
