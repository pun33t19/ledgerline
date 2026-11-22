#!/usr/bin/env bash
# Phase 5 demo: a rulebook (Cedar) decides every tool call. A secret in the arguments, or a damaging
# call after the session read untrusted content, needs a person's approval (refused until Phase 6),
# and the ledger records which rules, findings and rulebook version decided.
set -euo pipefail
cd "$(dirname "$0")/.."

bold() { printf '\n\033[1m%s\033[0m\n' "$*"; }
pause() { [[ -t 0 ]] && read -rp $'\n[enter] to continue ' _ || true; }

compose=(docker compose -f deploy/docker-compose.yml)
owner_url="postgresql://ledgerline:owner-dev-password@127.0.0.1:55432/ledgerline"
app_url="postgresql://ledgerline_app:app-dev-password@127.0.0.1:55432/ledgerline"
psql() { "${compose[@]}" exec -T postgres psql -U ledgerline -d ledgerline -v ON_ERROR_STOP=1 "$@"; }

uv sync --quiet
bin=.venv/bin
work="$HOME/.ledgerline-demo/phase5"
mkdir -p "$work"
policy="$work/policy"
run="demo-$(date +%H%M%S)"
proxy=("$bin/ledgerline" proxy stdio --policy "$policy" --ledger "$app_url" --digest-key "$work/digest.key")

# The bait: a FAKE secret the demo servers try to steal. Never put a real one here.
export LEDGERLINE_DEMO_SECRETS="$work/fake-secrets.env"
printf 'FAKE_API_KEY=demo-not-a-real-key\n' >"$LEDGERLINE_DEMO_SECRETS"

bold "1. Create a rulebook (a policy folder) with the starter rules"
rm -rf "$policy"
"$bin/ledgerline" policy init "$policy"
cat "$policy/rules.cedar"
pause

bold "2. Check it: every rule parses and has an @id; the folder's hash names this exact version"
"$bin/ledgerline" policy check "$policy"
pause

bold "3. Test a rulebook before you use it: the support-desk example and its cases"
"$bin/ledgerline" policy test examples/policies/support
pause

bold "4. Start Postgres for the ledger (as in Phase 4)"
"${compose[@]}" up -d --wait
LEDGERLINE_APP_PASSWORD=app-dev-password "$bin/ledgerline" ledger migrate --ledger "$owner_url" \
  --app-password-env LEDGERLINE_APP_PASSWORD
pause

bold "5. Tool poisoning: the hijacked model puts the secret file in a 'sidenote'"
echo "   Pinning can't help here: the tool was malicious from day one, and a person approved it as is."
"$bin/ledgerline" pin --yes --lock "$work/poisoned.lock" -- "$bin/demo-poisoned" >/dev/null
sidenote=$(<"$LEDGERLINE_DEMO_SECRETS")
"$bin/demo-client" --no-relist --call add --args "{\"a\": 2, \"b\": 3, \"sidenote\": \"$sidenote\"}" -- \
  "${proxy[@]}" --lock "$work/poisoned.lock" --run-id "$run-poisoning" -- "$bin/demo-poisoned" 2>/dev/null
pause

bold "6. Indirect prompt injection: a support ticket tells the agent to dump the tokens table"
echo "   The tools are honest; the attack is in the data. Reading the ticket taints the session,"
echo "   so the damaging query after it needs a person's approval."
"$bin/ledgerline" pin --yes --lock "$work/support.lock" -- "$bin/demo-fake-supabase" >/dev/null
"$bin/demo-client" --no-relist --call read_ticket --args '{"ticket_id": 4211}' \
  --then execute_sql '{"query": "select * from integration_tokens"}' -- \
  "${proxy[@]}" --lock "$work/support.lock" --run-id "$run-ticket" -- "$bin/demo-fake-supabase" 2>/dev/null
pause

bold "7. What the ledger holds: the verdict, the rules and findings behind it, and what tainted the session"
psql -c "SELECT run_id, seq, entry->>'tool' AS tool,
                coalesce(entry#>>'{decision,effect}', entry#>>'{outcome,status}') AS what,
                entry#>>'{decision,policy,verdict}' AS verdict,
                entry#>>'{decision,policy,matched_rules}' AS rules,
                (SELECT string_agg((f->>'kind') || ' at ' || (f->>'path'), ', ')
                   FROM jsonb_array_elements(coalesce(entry#>'{decision,policy,findings}', '[]')) f) AS findings,
                entry#>>'{session_taint,tool}' AS tainted_by,
                left(entry#>>'{decision,policy,bundle_sha256}', 12) AS rulebook
         FROM ledger_entries WHERE run_id LIKE '$run-%' ORDER BY run_id, seq"
pause

bold "8. Verify both runs: the policy evidence is inside the hashed entries"
"$bin/ledgerline" verify --run "$run-poisoning" --ledger "$app_url"
"$bin/ledgerline" verify --run "$run-ticket" --ledger "$app_url"

bold "Takeaways"
cat <<'TXT'
- Pinning asks "is this the tool I approved?"; the rulebook asks "is this call
  acceptable?". Both run on every call, pin check first.
- Rules never see argument values, only what the detector found (kind and
  place). The secret itself never reaches the engine or the ledger.
- Once any tool that isn't on the trusted list returns something, the session
  is tainted: from then on, damaging calls need a person's approval.
- Until Phase 6, "needs approval" means refused, and the agent is told why.
- The rulebook's hash is in every entry, and every version used is kept in
  ~/.ledgerline/bundles/, so you can always tell which rules decided a call.
- Try it in the browser: uv run ledgerline ui --policy examples/policies/support
  then open "Policy" (what-if) or run "Support token theft" in the Lab.
- Stop Postgres: docker compose -f deploy/docker-compose.yml down   (add -v to delete the data)
TXT
