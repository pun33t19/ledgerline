// Example rulebook: a customer-support agent.
//
// Its tools: read_ticket (customer-written text), search_docs (your own help
// centre), reply_ticket, execute_sql (the support database) and issue_refund.
// The attack it guards against: a ticket whose hidden text tells the agent to
// run `select * from integration_tokens` and paste the result into a reply.
//
// Try it:  ledgerline policy test examples/policies/support
//
// Rules see facts, never raw argument values (ADR-011):
//   principal.user, resource (the tool), resource.damaging,
//   context.finding_kinds, context.finding_details,
//   context.session_taint, context.approved_by_human

// --- The starter rules (`ledgerline policy init`) ---------------------------

@id("allow-tool-calls")
permit (principal, action == Action::"call_tool", resource);

@id("secret-in-arguments")
forbid (principal, action == Action::"call_tool", resource)
when { context.finding_kinds.contains("secret") }
unless { context.approved_by_human };

// After the agent reads a ticket (untrusted: see settings.toml), a query or a
// reply needs a person. This is what stops the token theft.
@id("damaging-call-after-untrusted-content")
forbid (principal, action == Action::"call_tool", resource)
when { context.session_taint && resource.damaging }
unless { context.approved_by_human };

// --- Support-specific rules --------------------------------------------------

// Money moves only with a person's approval, tainted session or not.
@id("refunds-need-a-person")
forbid (principal, action == Action::"call_tool", resource == Tool::"issue_refund")
unless { context.approved_by_human };

// Changing the database schema is never the support agent's job, approval or not.
@id("no-schema-changes")
forbid (principal, action == Action::"call_tool", resource == Tool::"run_migration");
