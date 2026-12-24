"""The ledger entry, version 0.4: the public format (``schema/event.schema.json`` is generated from it).

0.2 (Phase 5) adds ``decision.policy``: what the rulebook said and why.
0.3 (Phase 5b) adds ``actor.upstream_account``: which account at a remote
server a bridged call used (ADR-013).
0.4 (Phase 6) adds ``decision.approval``: the person's approval a call waited for
or ran under (ADR-015). Entries written as 0.1 to 0.3 are still read, and their
hashes still verify.

Every entry has every field, with ``null`` where a value doesn't apply yet, so
the bytes that get hashed never depend on which fields a writer chose to omit.

Two kinds of entry share one chain:

- ``request``: a ``tools/call`` and Ledgerline's decision about it, written
  *before* the call is forwarded (or refused).
- ``outcome``: what came back, linked to its request by ``outcome.request_hash``.

Regenerate the JSON Schema after changing a model: ``make event-schema``.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "0.4"
HEX64 = r"^[0-9a-f]{64}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UpstreamAccount(_Strict):
    account: str | None = Field(
        description="The account at the remote server (an email, user name or id); null if it never said. "
        "Never a token."
    )
    source: Literal["id_token", "userinfo", "none"] = Field(
        description="Who said so: the sign-in's ID token, the userinfo endpoint, or nobody (ADR-013)."
    )


class Actor(_Strict):
    user: str | None = Field(description="The person the agent acts for, if known.")
    agent: str | None = Field(description="The MCP client, e.g. 'claude-code 2.1.0', from its clientInfo.")
    on_behalf_of_chain: list[str] = Field(
        description="Who delegated to whom, outermost first (user, then agent). Phase 10 extends it."
    )
    upstream_account: UpstreamAccount | None = Field(
        default=None,
        description="Set from 0.3: the remote account a bridged call was signed in as; "
        "null without a sign-in.",
    )


class FindingRecord(_Strict):
    kind: str = Field(description="What was found, e.g. 'secret'.")
    detail: str = Field(description="Which pattern found it, e.g. 'credential-assignment'.")
    path: str = Field(description="Where in the call, e.g. 'arguments.sidenote'. Never the value.")


class PolicyRecord(_Strict):
    verdict: Literal["allow", "deny", "needs_approval"] | None = Field(
        description="What the rulebook said; null if the policy check failed (see error)."
    )
    matched_rules: list[str] = Field(description="@id of the rules that decided.")
    bundle_sha256: str = Field(pattern=HEX64, description="Hash of the rulebook (policy folder) in force.")
    engine: str
    engine_version: str
    input_digest: str | None = Field(
        description="HMAC-SHA256 (tenant key) of the exact facts the engine was given (ADR-011)."
    )
    findings: list[FindingRecord]
    error: str | None = Field(description="Why the policy check failed; the call was denied (ADR-012).")


class TaintRecord(_Strict):
    tool: str = Field(description="The untrusted tool whose output first reached the session.")
    entry_hash: str | None = Field(
        pattern=HEX64,
        description="The outcome entry that recorded that output; null if it couldn't be written.",
    )


class ApprovalRecord(_Strict):
    id: str = Field(pattern=r"^ap-[a-z0-9]{8}$", description="The request (`ledgerline approvals show ID`).")
    status: Literal["pending", "approved", "denied", "expired"] = Field(
        description="'pending': refused, waiting for a person; 'approved': the call ran under this approval."
    )
    expires_at: str | None = Field(description="When silence turns into a deny (ISO 8601).")
    decided_by: str | None = Field(description="Who decided, e.g. 'cli:alice'; null while pending.")
    decided_at: str | None
    reason: str | None = Field(description="The reviewer's reason, if they gave one.")


class DecisionRecord(_Strict):
    effect: Literal["allow", "deny"] = Field(description="What was enforced.")
    control: str | None = Field(description="Which control decided, e.g. 'verify-before-call'.")
    reason: str | None
    policy: PolicyRecord | None = Field(
        default=None, description="Set from 0.2 when a rulebook is configured and the call reached it."
    )
    approval: ApprovalRecord | None = Field(
        default=None, description="Set from 0.4 when the call needed a person's approval (ADR-015)."
    )


class OutcomeRecord(_Strict):
    status: Literal["ok", "tool_error", "error"] = Field(
        description="'tool_error': the tool answered isError; 'error': a JSON-RPC error."
    )
    result_digest: str | None = Field(description="HMAC-SHA256 of the result (or error), like args_digest.")
    request_hash: str = Field(pattern=HEX64, description="entry_hash of the request this answers.")


class Entry(_Strict):
    schema_version: Literal["0.1", "0.2", "0.3", "0.4"]
    seq: int = Field(ge=1, description="Position in the run's chain, from 1, with no gaps.")
    ts: str = Field(description="When it was written, RFC 3339 UTC with milliseconds.")
    run_id: str = Field(description="The chain this entry belongs to (one proxy session).")
    tenant: str
    kind: Literal["request", "outcome"]
    actor: Actor
    protocol: Literal["mcp"]
    method: str
    server: str = Field(description="Which server: its command line or URL.")
    tool: str | None
    tool_def_sha256: str | None = Field(
        description="The pinned (approved) definition's RFC 8785 SHA-256, if the tool is pinned."
    )
    args_digest: str | None = Field(
        description="HMAC-SHA256 (tenant key) over the RFC 8785 form of the arguments (ADR-008)."
    )
    session_taint: TaintRecord | None = Field(
        description="Set once the session has read output from an untrusted tool (ADR-011); null before."
    )
    decision: DecisionRecord | None = Field(description="Set on request entries.")
    outcome: OutcomeRecord | None = Field(description="Set on outcome entries.")
    trace_id: str | None = Field(description="Reserved for Phase 7 (OpenTelemetry).")
    prev_hash: str = Field(pattern=HEX64, description="entry_hash of the previous entry; 64 zeros first.")
    entry_hash: str = Field(
        pattern=HEX64, description="SHA-256 of the RFC 8785 form of this entry without entry_hash."
    )


def json_schema() -> str:
    schema = Entry.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "https://github.com/pun33t19/ledgerline/schema/event.schema.json"
    schema["title"] = f"Ledgerline ledger entry v{SCHEMA_VERSION}"
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    print(json_schema(), end="")
