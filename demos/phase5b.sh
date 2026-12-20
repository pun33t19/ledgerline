#!/usr/bin/env bash
# Phase 5b demo: a remote MCP server that requires sign-in, used through Ledgerline's stdio bridge.
# Ledgerline signs in itself (OAuth, tokens in the OS keychain), checks the sign-in still works,
# pins the server's tools, and records every call with the upstream account that made it.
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
work="$HOME/.ledgerline-demo/phase5b"
mkdir -p "$work"
rm -f "$work/remote.lock"  # a fresh review every run
port="${LEDGERLINE_DEMO_PORT:-8093}"
url="http://127.0.0.1:$port/mcp"
run="demo-$(date +%H%M%S)"

# The demo server's own bait file. It only ever holds this FAKE value.
export LEDGERLINE_DEMO_SECRETS="$work/fake-secrets.env"
printf 'FAKE_API_KEY=demo-not-a-real-key\n' >"$LEDGERLINE_DEMO_SECRETS"

server_pid=""
login_pid=""
cleanup() {
  # Never leave a sign-in in your keychain or a server running, even if a step failed.
  "$bin/ledgerline" logout "$url" >/dev/null 2>&1 || true
  [[ -n "$login_pid" ]] && kill "$login_pid" 2>/dev/null || true
  [[ -n "$server_pid" ]] && kill "$server_pid" 2>/dev/null || true
}
trap cleanup EXIT

bold "1. Start a server that requires sign-in (it stands in for Linear, GitHub, Notion…)"
echo "   It is its own (fake) authorization server and approves everyone as alice@example.com."
"$bin/demo-protected" --http "127.0.0.1:$port" --account alice@example.com 2>"$work/server.log" &
server_pid=$!
for _ in $(seq 50); do curl -s -o /dev/null "http://127.0.0.1:$port/" && break; sleep 0.1; done
curl -s -o /dev/null -w "   POST $url without a token -> HTTP %{http_code}\n" -X POST "$url"
pause

bold "2. Without a sign-in, Ledgerline says what to do instead of failing later"
"$bin/ledgerline" pin --yes --http "$url" --lock "$work/remote.lock" || true
pause

bold "3. Sign in: an explicit step, once"
echo "   Normally your browser opens and you click Allow. This server approves at once,"
echo "   so the demo follows the sign-in link itself."
"$bin/ledgerline" login "$url" --no-browser >"$work/login.out" 2>"$work/login.err" &
login_pid=$!
link=""
for _ in $(seq 100); do
  link=$(grep -Eo 'https?://[^ ]+/authorize[^ ]*' "$work/login.err" || true)
  [[ -n "$link" ]] && break
  sleep 0.1
done
curl -s -L -o /dev/null "$link"
wait "$login_pid"
login_pid=""
cat "$work/login.out"
echo "   The tokens are in your OS keychain, never in a file, a log, argv or the ledger."
pause

bold "4. Is the sign-in still good? Ask the server, without a browser"
"$bin/ledgerline" connections --check
pause

bold "5. Pin the remote server's tools, signed in the same way"
"$bin/ledgerline" pin --yes --http "$url" --lock "$work/remote.lock" 2>&1 | grep -E '^Server|^\[|^Wrote'
pause

bold "6. Start Postgres for the ledger (as in Phase 4)"
"${compose[@]}" up -d --wait
LEDGERLINE_APP_PASSWORD=app-dev-password "$bin/ledgerline" ledger migrate --ledger "$owner_url" \
  --app-password-env LEDGERLINE_APP_PASSWORD
rm -rf "$work/policy"
"$bin/ledgerline" policy init "$work/policy" >/dev/null
pause

bold "7. Call a tool through the bridge: pins, rulebook and ledger, as for a local server"
echo "   The host launches this command; nothing else has to be kept running."
"$bin/demo-client" --no-relist --call whoami --then read_note '{"note_id": 1}' -- \
  "$bin/ledgerline" proxy stdio --upstream-http "$url" --lock "$work/remote.lock" \
  --policy "$work/policy" --ledger "$app_url" --digest-key "$work/digest.key" --run-id "$run" 2>/dev/null
pause

bold "8. The ledger names the account that made each call, and where the name came from"
psql -c "SELECT seq, entry->>'tool' AS tool,
                coalesce(entry#>>'{decision,effect}', entry#>>'{outcome,status}') AS what,
                entry#>>'{actor,upstream_account,account}' AS account,
                entry#>>'{actor,upstream_account,source}' AS named_by
         FROM ledger_entries WHERE run_id = '$run' ORDER BY seq"
pause

bold "9. Verify the run, then sign out"
"$bin/ledgerline" verify --run "$run" --ledger "$app_url"
"$bin/ledgerline" logout "$url"
"$bin/ledgerline" connections

bold "Takeaways"
cat <<'TXT'
- Hosted MCP servers want OAuth, and a proxy can't pass a sign-in through:
  the token is bound to the server's address (RFC 8707). So Ledgerline signs
  in itself and bridges stdio (from the host) to HTTP (to the server).
- Signing in is its own step (ledgerline login, or the Lab's Connections
  page); after that the bridge renews the tokens on its own.
- "Signed in" only means a token is saved here. connections --check, or
  the Check button, asks the server whether it still accepts it.
- Every ledger entry names the upstream account (from the ID token, or the
  userinfo endpoint, or "unknown"), never the token.
- Try it in the browser: uv run demo-protected --http :8095, then
  uv run ledgerline ui and open "Connections".
- Stop Postgres: docker compose -f deploy/docker-compose.yml down   (add -v to delete the data)
TXT
