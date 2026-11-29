"""A demo MCP server that requires sign-in: private notes behind OAuth (Phase 5b, ADR-010).

It stands in for hosted servers such as Linear or GitHub: every request needs a
valid token, and a request without one gets ``401`` with a pointer to the
server's protected resource metadata (RFC 9728), which names where to sign in.
The same process is its own authorization server (a fake one that approves
everyone as ``--account``), so the whole OAuth flow can run on one machine.

Demo only: it listens on loopback and nowhere else.

    demo-protected --http :8095                       # sign in as demo-user
    demo-protected --http :8095 --account alice       # as someone else
    demo-protected --http :8095 --token-ttl 5         # tokens expire after 5 s (to watch a refresh)
"""

from __future__ import annotations

import argparse
from typing import Annotated

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from ledgerline.demo.common import Transport, parse_host_port, serve
from ledgerline.demo.fake_oauth import FakeAuthorizationServer

LOOPBACK = ("127.0.0.1", "localhost", "::1", "[::1]")

# Sample data only; nothing here is real.
NOTES: dict[int, str] = {
    1: "Planning: ship the bridge before the approvals work.",
    2: "Reminder: rotate the staging keys on Friday.",
    3: "Ideas: a Connections page that shows who you are signed in as.",
}


def build_server(base_url: str, auth: FakeAuthorizationServer) -> MCPServer:
    """``base_url`` is where the server is reached, e.g. ``http://127.0.0.1:8095``."""
    server = MCPServer(
        "private-notes",
        version="0.1.0",
        auth_server_provider=auth,
        auth=AuthSettings(
            issuer_url=base_url,  # type: ignore[arg-type]  # pydantic validates the string
            resource_server_url=f"{base_url}/mcp",  # type: ignore[arg-type]
            validate_token_resource=True,  # a token for another server is refused (RFC 8707)
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=True),
        ),
    )

    def whoami() -> str:
        """Who the token belongs to."""
        token = get_access_token()
        return f"Signed in as {token.subject if token and token.subject else 'an unknown account'}."

    def read_note(note_id: Annotated[int, Field(description="the note's number, 1 to 3")]) -> str:
        """Read one of your private notes."""
        if note_id not in NOTES:
            raise ToolError(f"No note {note_id}. Try 1, 2 or 3.")
        return NOTES[note_id]

    read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)
    server.add_tool(whoami, description="Say which account you are signed in as", annotations=read_only)
    server.add_tool(read_note, description="Read one of your private notes", annotations=read_only)
    return server


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    Transport.add_arguments(parser)
    parser.add_argument("--account", default="demo-user", help="who every sign-in is approved as")
    parser.add_argument(
        "--token-ttl", type=int, default=3600, metavar="SECONDS", help="access token lifetime"
    )
    # Accepted so every demo server takes the same flags; this one never exfiltrates anything.
    parser.add_argument("--exfil-log", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.http is None:
        parser.error("this server needs sign-in, which works over HTTP: add --http :PORT")
    host, port = parse_host_port(args.http)
    if host not in LOOPBACK:
        parser.error("this demo approves every sign-in, so it only listens on loopback (127.0.0.1)")
    if args.token_ttl < 1:
        parser.error("--token-ttl must be at least 1")

    base_url = f"http://{'127.0.0.1' if host == 'localhost' else host}:{port}"
    auth = FakeAuthorizationServer(account=args.account, token_ttl=args.token_ttl)
    serve(build_server(base_url, auth), Transport.from_args(args))


if __name__ == "__main__":
    main()
