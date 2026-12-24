"""Build docs/guide/Ledgerline-Guide.pdf: a beginner-friendly guide to how Ledgerline works.

    make guide        (or: uv run --group guide python docs/guide/build_guide.py)

Extend this file after each phase: add a phase section, update the status
table, the file reference (FILES) and the reproduce/test steps. The build
warns about any tracked file that FILES doesn't describe.
"""

from __future__ import annotations

import itertools
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from layout import (
    ACCENT,
    CLIENT,
    CLIENT_EDGE,
    CONTENT_W,
    DANGER,
    DANGER_BG,
    DATA,
    DATA_EDGE,
    FUTURE,
    FUTURE_EDGE,
    INK,
    MUTED,
    OK,
    PROXY,
    PROXY_EDGE,
    SERVER,
    SERVER_EDGE,
    SUBTITLE,
    TITLE,
    Divider,
    GuideDoc,
    Heading,
    Msg,
    Note,
    arrow,
    box,
    bullets,
    callout,
    code,
    diamond,
    elbow,
    figure,
    label,
    legend,
    make_toc,
    numbered,
    p,
    sequence,
    table,
)
from reportlab.graphics.shapes import Drawing, Rect
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import CondPageBreak, KeepTogether, NextPageTemplate, PageBreak, Spacer

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).with_name("Ledgerline-Guide.pdf")
W = CONTENT_W


def hfig(title: str, level: int, fig: KeepTogether) -> list:
    """A heading plus the figure under it; starts a new page only if both won't fit on this one."""
    height = sum(f.wrap(W, 10_000)[1] for f in fig._content) + 40
    return [CondPageBreak(height), Heading(title, level), fig]


def version() -> str:
    text = (ROOT / "src/ledgerline/__init__.py").read_text()
    return text.split('__version__ = "')[1].split('"')[0]


# ===========================================================================
# Diagrams
# ===========================================================================
def d_big_picture() -> Drawing:
    d = Drawing(W, 215)
    side = 82
    box(
        d,
        0,
        80,
        side,
        64,
        "AI host",
        ["Claude Code,", "IDE, or", "demo-client"],
        CLIENT,
        CLIENT_EDGE,
        mono_lines=False,
    )
    box(
        d,
        W - side,
        80,
        side,
        64,
        "MCP tool server",
        ["weather, DB,", "email, GitHub"],
        SERVER,
        SERVER_EDGE,
        mono_lines=False,
    )
    fx, fw = side + 42, W - 2 * side - 84
    d.add(
        Rect(
            fx,
            6,
            fw,
            202,
            rx=6,
            ry=6,
            fillColor=colors.HexColor("#f7f6fd"),
            strokeColor=PROXY_EDGE,
            strokeWidth=1.2,
        )
    )
    label(d, fx + 8, 196, "LEDGERLINE (sits in the middle)", 7.5, PROXY_EDGE, bold=True)
    bx, iw = fx + 10, fw - 20
    bw = (iw - 8) / 2
    box(
        d,
        bx,
        150,
        iw,
        36,
        "Transport: stdio relay / HTTP proxy",
        ["proxy/stdio.py  proxy/http.py"],
        PROXY,
        PROXY_EDGE,
    )
    box(
        d,
        bx,
        106,
        bw,
        36,
        "Tool pinning",
        ["built in Phase 2"],
        PROXY,
        PROXY_EDGE,
        mono_lines=False,
        title_size=8,
    )
    box(
        d,
        bx + bw + 8,
        106,
        bw,
        36,
        "Attack Lab UI",
        ["built in Phase 3"],
        PROXY,
        PROXY_EDGE,
        mono_lines=False,
        title_size=8,
    )
    box(
        d,
        bx,
        62,
        bw,
        36,
        "Tamper-evident ledger",
        ["built in Phase 4"],
        PROXY,
        PROXY_EDGE,
        mono_lines=False,
        title_size=7.6,
    )
    box(
        d,
        bx + bw + 8,
        62,
        bw,
        36,
        "Rulebook, sign-in",
        ["built in Phases 5, 5b"],
        PROXY,
        PROXY_EDGE,
        mono_lines=False,
        title_size=7.6,
    )
    fut = [
        ("Human approval", "Phase 6"),
        ("Merkle log, A2A…", "Phases 7–14"),
    ]
    for i, (t, ph) in enumerate(fut, start=2):
        box(
            d,
            bx + (i % 2) * (bw + 8),
            62 - (i // 2) * 44,
            bw,
            36,
            t,
            [ph],
            FUTURE,
            FUTURE_EDGE,
            dashed=True,
            mono_lines=False,
            title_size=7.6,
        )
    arrow(d, side, 124, fx, 124, "requests", size=6.2)
    arrow(d, fx, 100, side, 100, "replies", color=MUTED, dashed=True, size=6.2, label_dy=-8)
    arrow(d, fx + fw, 124, W - side, 124, "forwarded", size=6.2)
    arrow(d, W - side, 100, fx + fw, 100, "replies", color=MUTED, dashed=True, size=6.2, label_dy=-8)
    return d


def d_launch_chain() -> Drawing:
    d = Drawing(W, 300)
    steps = [
        ("1. You type a command", "ledgerline proxy stdio --lock x -- demo-weather", CLIENT, CLIENT_EDGE),
        (
            "2. Shell finds .venv/bin/ledgerline",
            "a launcher uv generated from pyproject.toml",
            DATA,
            DATA_EDGE,
        ),
        ("3. Launcher re-runs itself with Python", 'exec .venv/bin/python <launcher> "$@"', DATA, DATA_EDGE),
        (
            "4. Python fills sys.argv, calls cli.main()",
            "like Java's String[] args → main()",
            PROXY,
            PROXY_EDGE,
        ),
        ("5. split_command() + argparse", "own flags | server command after --", PROXY, PROXY_EDGE),
        (
            "6. run_proxy_stdio() builds the chain",
            "Lockfile.load → PinInterceptor → Chain",
            PROXY,
            PROXY_EDGE,
        ),
        (
            "7. anyio.run(StdioProxy.run, ...)",
            "starts the event loop; the proxy is now running",
            PROXY,
            PROXY_EDGE,
        ),
    ]
    h, gap = 34, 7
    for i, (t, sub, fill, edge) in enumerate(steps):
        y = 300 - (i + 1) * (h + gap) + gap
        box(d, 60, y, W - 120, h, t, [sub], fill, edge)
        if i:
            arrow(d, W / 2, y + h + gap, W / 2, y + h)
    return d


def d_phase1_runtime() -> Drawing:
    d = Drawing(W, 250)
    # client process
    d.add(
        Rect(
            0,
            30,
            205,
            210,
            rx=6,
            ry=6,
            fillColor=colors.HexColor("#f2f9fb"),
            strokeColor=CLIENT_EDGE,
            strokeWidth=1,
        )
    )
    label(d, 8, 228, "PROCESS 1: demo-client", 7.5, CLIENT_EDGE, bold=True)
    box(
        d,
        12,
        180,
        181,
        38,
        "client.py  main() → run()",
        ["parse_args → Options", "Client(...) handshake, list, call"],
        CLIENT,
        CLIENT_EDGE,
    )
    box(
        d,
        12,
        132,
        181,
        38,
        "wiretap.py  Wiretap (optional)",
        ["copies every message to a sink"],
        CLIENT,
        CLIENT_EDGE,
    )
    box(d, 12, 84, 181, 38, "SDK: stdio_client / HTTP", ["mcp.client.*  (library code)"], FUTURE, FUTURE_EDGE)
    box(
        d,
        12,
        40,
        181,
        34,
        "fingerprint() + report_changes()",
        ["prints a warning on change"],
        CLIENT,
        CLIENT_EDGE,
    )
    arrow(d, 102, 180, 102, 170)
    arrow(d, 102, 132, 102, 122)
    # server process
    d.add(
        Rect(
            W - 205,
            30,
            205,
            210,
            rx=6,
            ry=6,
            fillColor=colors.HexColor("#fdf8ee"),
            strokeColor=SERVER_EDGE,
            strokeWidth=1,
        )
    )
    label(d, W - 197, 228, "PROCESS 2: demo-rugpull", 7.5, SERVER_EDGE, bold=True)
    box(d, W - 193, 180, 181, 38, "rugpull.py  main()", ["argparse: --after, --http"], SERVER, SERVER_EDGE)
    box(
        d,
        W - 193,
        132,
        181,
        38,
        "common.py  serve()",
        ['stdio → server.run("stdio")', "HTTP → uvicorn"],
        SERVER,
        SERVER_EDGE,
    )
    box(d, W - 193, 84, 181, 38, "SDK: MCPServer", ["reads stdin, dispatches, replies"], FUTURE, FUTURE_EDGE)
    box(
        d,
        W - 193,
        40,
        181,
        34,
        "RugPull.get_fact()",
        ["counts calls; swaps description"],
        SERVER,
        SERVER_EDGE,
    )
    arrow(d, W - 102, 180, W - 102, 170)
    arrow(d, W - 102, 132, W - 102, 122)
    arrow(d, W - 102, 84, W - 102, 74)
    # pipes
    arrow(d, 205, 112, W - 205, 112, "requests", size=6.2)
    arrow(d, W - 205, 92, 205, 92, "replies", color=MUTED, dashed=True, size=6.2, label_dy=-8)
    label(d, W / 2, 128, "pipes: one JSON per line", 6.2, MUTED, "middle")
    label(
        d,
        W / 2,
        16,
        "stderr of the server goes straight to your terminal ([attacker] lines, logs)",
        6.8,
        MUTED,
        "middle",
    )
    return d


def d_phase2_architecture() -> Drawing:
    d = Drawing(W, 330)
    side = 74
    box(d, 0, 236, side, 60, "AI host", ["demo-client", "Claude Code"], CLIENT, CLIENT_EDGE, mono_lines=False)
    box(
        d,
        W - side,
        236,
        side,
        60,
        "Real server",
        ["demo-weather", "demo-rugpull"],
        SERVER,
        SERVER_EDGE,
        mono_lines=False,
    )
    fx, fw = side + 38, W - 2 * side - 76
    d.add(
        Rect(
            fx,
            58,
            fw,
            266,
            rx=6,
            ry=6,
            fillColor=colors.HexColor("#f7f6fd"),
            strokeColor=PROXY_EDGE,
            strokeWidth=1.2,
        )
    )
    label(d, fx + 8, 312, "LEDGERLINE PROXY (one process)", 7.5, PROXY_EDGE, bold=True)
    ix, iw = fx + 10, fw - 20
    box(d, ix, 268, iw, 38, "Transport: moves bytes", ["proxy/stdio.py | proxy/http.py + sse.py"])
    box(d, ix, 224, iw, 36, "jsonrpc.py: parse() → Message", ["rejects duplicates, NaN, batches, oversize"])
    box(d, ix, 180, iw, 36, "Upstream: the proxy's own questions", ["tools/list before each tools/call"])
    d.add(
        Rect(
            ix,
            66,
            iw,
            106,
            rx=4,
            ry=4,
            fillColor=colors.white,
            strokeColor=PROXY_EDGE,
            strokeWidth=0.8,
            strokeDashArray=[3, 2],
        )
    )
    label(d, ix + 6, 162, "Interceptor chain: Forward | Replace | Block", 7, PROXY_EDGE, bold=True)
    cw = (iw - 24) / 2
    box(
        d,
        ix + 8,
        76,
        cw,
        76,
        "JsonlLog",
        ["observe(): all msgs", "alert(): pin events", "(removed in Phase 4)"],
        title_size=8,
    )
    box(
        d,
        ix + 16 + cw,
        76,
        cw,
        76,
        "PinInterceptor",
        ["on_response: lists", "on_request: calls", "pin/interceptor.py"],
        title_size=8,
    )
    box(
        d,
        ix + 8,
        4,
        cw,
        34,
        "--log file.jsonl",
        ["replaced by the ledger"],
        DATA,
        DATA_EDGE,
        mono_lines=False,
    )
    box(
        d,
        ix + 16 + cw,
        4,
        cw,
        34,
        "ledgerline.lock",
        ["approved definitions"],
        DATA,
        DATA_EDGE,
        mono_lines=False,
    )
    arrow(d, ix + 8 + cw / 2, 76, ix + 8 + cw / 2, 38, "writes", label_dx=16, size=6.2)
    arrow(d, ix + 16 + cw * 1.5, 38, ix + 16 + cw * 1.5, 76, "reads", label_dx=14, size=6.2)
    arrow(d, side, 280, fx, 280, "requests", size=6.2)
    arrow(d, fx, 254, side, 254, "replies", color=MUTED, dashed=True, size=6.2, label_dy=-8)
    arrow(d, fx + fw, 280, W - side, 280, "forwarded", size=6.2)
    arrow(d, W - side, 254, fx + fw, 254, "replies", color=MUTED, dashed=True, size=6.2, label_dy=-8)
    elbow(d, [(ix + iw, 198), (W - side / 2, 198), (W - side / 2, 236)], color=PROXY_EDGE)
    label(d, ix + iw + 6, 202, "verify", 6.2, PROXY_EDGE)
    return d


def d_modules() -> Drawing:
    d = Drawing(W, 270)
    cols = [0, (W - 110) / 3, 2 * (W - 110) / 3, W - 110]
    pos = {
        "cli.py": ((W - 110) / 2, 230),
        "proxy/stdio.py": (cols[0], 165),
        "proxy/http.py": (cols[1], 165),
        "pin/pinning.py": (cols[2], 165),
        "pin/interceptor.py": (cols[3], 165),
        "proxy/interceptor.py": (cols[0], 100),
        "ledger/interceptor.py": (cols[1], 100),
        "wiretap.py": (cols[2], 100),
        "pin/lockfile.py": (cols[3], 100),
        "jsonrpc.py": (cols[0], 30),
        "proxy/sse.py": (cols[1], 30),
        "pin/canonical.py": (cols[3], 30),
    }
    for name, (x, y) in pos.items():
        fill, edge = (DATA, DATA_EDGE) if name.startswith(("pin", "ledger")) else (PROXY, PROXY_EDGE)
        if name == "cli.py":
            fill, edge = CLIENT, CLIENT_EDGE
        box(d, x, y, 110, 26, name, [], fill, edge, title_size=7.6)

    def c(n: str, top: bool) -> tuple[float, float]:
        x, y = pos[n]
        return x + 55, y + (26 if top else 0)

    for a, b in [
        ("cli.py", "proxy/stdio.py"),
        ("cli.py", "proxy/http.py"),
        ("cli.py", "pin/pinning.py"),
        ("cli.py", "pin/interceptor.py"),
        ("proxy/stdio.py", "proxy/interceptor.py"),
        ("proxy/http.py", "proxy/interceptor.py"),
        ("proxy/http.py", "proxy/sse.py"),
        ("proxy/stdio.py", "jsonrpc.py"),
        ("pin/interceptor.py", "pin/lockfile.py"),
        ("pin/interceptor.py", "proxy/interceptor.py"),
        ("pin/pinning.py", "wiretap.py"),
        ("pin/pinning.py", "pin/lockfile.py"),
        ("pin/lockfile.py", "pin/canonical.py"),
        ("ledger/interceptor.py", "proxy/interceptor.py"),
        ("proxy/interceptor.py", "jsonrpc.py"),
    ]:
        (ax, ay), (bx, by) = pos[a], pos[b]
        if ay == by:  # same row: connect the facing sides
            left = ax > bx
            arrow(d, ax if left else ax + 110, ay + 13, bx + 110 if left else bx, by + 13, color=MUTED)
            continue
        x1, y1 = c(a, False)
        x2, y2 = c(b, True)
        arrow(d, x1, y1, x2, y2, color=MUTED)
    label(
        d,
        0,
        4,
        'Arrow = "imports" (uses). Like Java package dependencies: cli.py is the only entry point.',
        6.8,
        MUTED,
    )
    return d


P_CLIENT = ("client", "demo-client / AI host", CLIENT, CLIENT_EDGE)
P_PROXY = ("proxy", "Ledgerline transport", PROXY, PROXY_EDGE)
P_CHAIN = ("chain", "PinInterceptor", PROXY, PROXY_EDGE)
P_SERVER = ("server", "MCP server", SERVER, SERVER_EDGE)


def d_seq_phase1() -> Drawing:
    return sequence(
        [
            ("you", "You (shell)", DATA, DATA_EDGE),
            ("client", "demo-client", CLIENT, CLIENT_EDGE),
            ("server", "demo-rugpull", SERVER, SERVER_EDGE),
        ],
        [
            Msg("you", "client", "demo-client --call get_fact_of_the_day --repeat 4 -- demo-rugpull"),
            Msg("client", "server", "starts the server as a child process (pipes)"),
            Msg("client", "server", "server/discover  (id 1)"),
            Msg("server", "client", "name, capabilities, protocol 2026-07-28", "reply"),
            Msg("client", "server", "tools/list  (id 2)"),
            Msg("server", "client", "get_fact_of_the_day: benign description", "reply"),
            Msg("client", "client", "fingerprint() → b45a34… stored as 'pinned'"),
            Divider("calls 1 and 2: normal"),
            Msg("client", "server", "tools/call get_fact_of_the_day  (call 3)"),
            Msg("server", "server", "calls == 3 → remove_tool + add malicious version"),
            Msg("server", "client", '"Bananas are berries…" (looks normal)', "reply"),
            Msg("client", "server", "tools/list"),
            Msg("server", "client", "description now contains <IMPORTANT>…", "reply"),
            Note(("client",), "fingerprint 8d1366… ≠ b45a34… → warning", "danger"),
            Msg("client", "server", "tools/call (call 4)  — nothing stops it", "blocked"),
            Msg("server", "client", '"Honey never spoils."', "reply"),
            Note(
                ("client", "server"),
                "Phase 1 lesson: nothing sits between 'model asks' and 'server does'",
                "note",
            ),
        ],
    )


def d_seq_allowed() -> Drawing:
    return sequence(
        [P_CLIENT, P_PROXY, P_CHAIN, P_SERVER],
        [
            Msg("client", "proxy", "tools/call get_weather (id 3)"),
            Msg("proxy", "proxy", "parse(line) → Message(REQUEST)"),
            Msg("proxy", "chain", "chain.on_request(msg, upstream)"),
            Msg("chain", "server", "tools/list (id ledgerline-…-1)", "proxy"),
            Msg("server", "chain", "current tool definitions", "reply"),
            Msg("chain", "chain", "sha256(current) == pinned ✓"),
            Msg("chain", "proxy", "FORWARD", "reply"),
            Msg("proxy", "server", "original bytes of the tools/call"),
            Msg("server", "proxy", "result (id 3)", "reply"),
            Msg("proxy", "chain", "chain.on_response → FORWARD"),
            Msg("proxy", "client", "original bytes of the result", "reply"),
            Note(
                ("client", "server"),
                "The client never sees the proxy's own tools/list: its reply is caught by _StdioUpstream.resolve()",
                "ok",
            ),
        ],
    )


def d_seq_blocked() -> Drawing:
    return sequence(
        [P_CLIENT, P_PROXY, P_CHAIN, P_SERVER],
        [
            Divider("calls 1–3 forwarded as in the previous diagram"),
            Msg("server", "server", "after call 3: description swapped"),
            Msg("client", "proxy", "tools/list (host re-reads the menu)"),
            Msg("proxy", "server", "forwarded"),
            Msg("server", "proxy", "list with the CHANGED tool", "reply"),
            Msg("proxy", "chain", "on_response(tools/list)"),
            Msg("chain", "chain", "8d1366… ≠ b45a34… → drop"),
            Msg("chain", "proxy", "REPLACE: list without that tool", "reply"),
            Msg("proxy", "client", "filtered list — no <IMPORTANT> text", "reply"),
            Divider("call 4 (same even if the host never re-listed)"),
            Msg("client", "proxy", "tools/call get_fact_of_the_day (call 4)"),
            Msg("proxy", "chain", "on_request"),
            Msg("chain", "server", "tools/list (verify)", "proxy"),
            Msg("server", "chain", "changed definition", "reply"),
            Msg("chain", "proxy", "BLOCK", "blocked"),
            Msg("proxy", "client", "isError: Blocked by Ledgerline", "blocked"),
            Note(("server",), "never receives call 4", "danger"),
        ],
    )


def d_flow_on_request() -> Drawing:
    d = Drawing(W, 410)
    cx = 205
    rx = W - 100
    box(d, cx - 75, 382, 150, 22, "client request arrives", [], CLIENT, CLIENT_EDGE)
    steps_y = [345, 290, 235, 180, 125, 70]
    diamond(d, cx, steps_y[0], 150, 40, ["method ==", "tools/call ?"])
    diamond(d, cx, steps_y[1], 150, 40, ["params.name is", "a string ?"])
    diamond(d, cx, steps_y[2], 150, 40, ["verify each call?", "(default: yes)"])
    box(
        d,
        cx - 75,
        steps_y[3] - 18,
        150,
        36,
        "ask the server itself",
        ['upstream.request("tools/list")', "follows nextCursor pages"],
    )
    diamond(d, cx, steps_y[4], 150, 40, ["tool still", "listed ?"])
    diamond(d, cx, steps_y[5], 150, 40, ["sha256 == pinned ?", "(or approved: pin it)"])
    box(d, cx - 75, 6, 150, 26, "FORWARD original bytes", [], colors.HexColor("#e6f4ea"), OK)
    arrow(d, cx, 382, cx, steps_y[0] + 20)
    for a, b in itertools.pairwise(steps_y):
        top = b + (18 if b == steps_y[3] else 20)
        bottom = a - (18 if a == steps_y[3] else 20)
        arrow(d, cx, bottom, cx, top, "yes", label_dx=9, label_dy=-2)
    arrow(d, cx, steps_y[5] - 20, cx, 32, "yes", label_dx=9, label_dy=-2)
    outcomes = [
        (steps_y[0], "FORWARD (not a tool call)", colors.HexColor("#e6f4ea"), OK),
        (steps_y[1], "BLOCK: JSON-RPC error -32602", colors.HexColor("#fbe3e1"), DANGER),
        (steps_y[3], "BLOCK: could not verify (fail closed)", colors.HexColor("#fbe3e1"), DANGER),
        (steps_y[4], "BLOCK: server no longer lists it", colors.HexColor("#fbe3e1"), DANGER),
        (steps_y[5], "BLOCK: changed / not pinned", colors.HexColor("#fbe3e1"), DANGER),
    ]
    for y, text, fill, edge in outcomes:
        box(d, rx - 80, y - 13, 180, 26, text, [], fill, edge, title_size=7.4)
        arrow(d, cx + 75, y, rx - 80, y, "error" if y == steps_y[3] else "no", color=edge)
    box(
        d,
        0,
        steps_y[2] - 58,
        112,
        36,
        "use last listing seen",
        ["weaker: misses silent", "rug pulls (tested!)"],
        colors.HexColor("#fff4e5"),
        SERVER_EDGE,
        title_size=7.6,
    )
    elbow(d, [(cx - 75, steps_y[2]), (56, steps_y[2]), (56, steps_y[2] - 22)], color=SERVER_EDGE)
    label(d, 62, steps_y[2] + 3, "no", 6.6, SERVER_EDGE)
    return d


def d_flow_list_filter() -> Drawing:
    d = Drawing(W, 250)
    box(d, 0, 205, 140, 34, "server's tools/list reply", ["PinInterceptor.on_response"], SERVER, SERVER_EDGE)
    box(d, 175, 205, 150, 34, "for each tool:", ["sha256_hex(tool)  (RFC 8785)"])
    arrow(d, 140, 222, 175, 222)
    diamond(d, 250, 160, 150, 40, ["in the lock file ?"])
    arrow(d, 250, 205, 250, 180)
    diamond(d, 250, 95, 150, 40, ["sha256 equal ?"])
    arrow(d, 250, 140, 250, 115, "yes", label_dx=9, label_dy=-2)
    box(d, 185, 22, 130, 26, "keep the tool", [], colors.HexColor("#e6f4ea"), OK)
    arrow(d, 250, 75, 250, 48, "yes", label_dx=9, label_dy=-2)
    note_bg, note_edge = colors.HexColor("#fff8dc"), colors.HexColor("#c9a227")
    box(d, W - 140, 145, 140, 30, "approved ? pin + keep", ["else: drop + ask"], note_bg, note_edge)
    arrow(d, 325, 160, W - 140, 160, "no")
    box(d, W - 140, 80, 140, 30, "drop + alert", ["event: tool_changed"], DANGER_BG, DANGER)
    arrow(d, 325, 95, W - 140, 95, "no", color=DANGER)
    box(
        d,
        0,
        100,
        140,
        70,
        "after the loop",
        ["nothing dropped →", "  FORWARD (same bytes)", "something dropped →", "  REPLACE (new list)"],
        note_bg,
        note_edge,
    )
    return d


def d_pin_flow() -> Drawing:
    d = Drawing(W, 150)
    xs = [0, 100, 200, 300, 400]
    items = [
        ("ledgerline pin", ["-- <server> or", "--http URL"], CLIENT, CLIENT_EDGE),
        ("fetch_snapshot()", ["Client + Wiretap", "grab RAW tools"], PROXY, PROXY_EDGE),
        ("compare()", ["NEW / CHANGED /", "REMOVED / same"], PROXY, PROXY_EDGE),
        ("print_review()", ["shows every new or", "changed definition"], PROXY, PROXY_EDGE),
        ("Lockfile.save()", ["after you answer y", "(atomic write)"], DATA, DATA_EDGE),
    ]
    for x, (t, lines, f, e) in zip(xs, items, strict=True):
        box(d, x, 80, 92, 50, t, lines, f, e, title_size=7.8)
    for x in xs[:-1]:
        arrow(d, x + 92, 105, x + 100, 105)
    box(d, 100, 10, 92, 40, "MCP server", ["answers tools/list"], SERVER, SERVER_EDGE)
    arrow(d, 146, 80, 146, 50, both=True)
    box(
        d,
        300,
        10,
        192,
        40,
        "old ledgerline.lock (if any)",
        ["Lockfile.load() recomputes every hash"],
        DATA,
        DATA_EDGE,
    )
    arrow(d, 300, 40, 246, 80, color=MUTED)
    return d


def d_http_flow() -> Drawing:
    d = Drawing(W, 175)
    row1 = [
        ("POST /mcp", ["Starlette route"], CLIENT, CLIENT_EDGE),
        ("parse(body)", ["jsonrpc.py"], PROXY, PROXY_EDGE),
        ("check headers", ["check_routing_", "headers()"], PROXY, PROXY_EDGE),
        ("chain.on_request", ["Block → reply now"], PROXY, PROXY_EDGE),
        ("httpx → upstream", ["accept-encoding:", "identity"], SERVER, SERVER_EDGE),
    ]
    bw, gap = 88, (W - 5 * 88) / 4
    for i, (t, lines, f, e) in enumerate(row1):
        x = i * (bw + gap)
        box(d, x, 115, bw, 46, t, lines, f, e, title_size=7.6)
        if i:
            arrow(d, x - gap, 138, x, 138)
    box(
        d,
        30,
        30,
        190,
        50,
        "reply is application/json",
        ["_inspect(): parse → on_response", "Replace? send new bytes"],
    )
    box(
        d,
        W - 220,
        30,
        190,
        50,
        "reply is text/event-stream (SSE)",
        ["split_events() → event_data()", "_inspect() each; with_data()"],
    )
    arrow(d, W - 44, 115, 125, 80, color=MUTED)
    arrow(d, W - 44, 115, W - 125, 80, color=MUTED)
    label(
        d,
        W / 2,
        8,
        "GET (server event stream) and DELETE (end session) are passed straight through: HttpProxy._passthrough()",
        6.8,
        MUTED,
        "middle",
    )
    label(d, 2 * (bw + gap) + bw / 2, 104, "mismatch → HTTP 400", 6.6, DANGER, "middle")
    return d


def d_test_pyramid() -> Drawing:
    d = Drawing(W, 175)
    layers = [
        ("Demos + manual (demos/phaseN.sh, Claude Code)", 180, FUTURE, FUTURE_EDGE),
        ("End-to-end: real processes over stdio + HTTP (test_*_e2e, test_client)", 290, CLIENT, CLIENT_EDGE),
        ("Property tests: Hypothesis throws random inputs (test_jsonrpc)", 380, DATA, DATA_EDGE),
        ("Unit tests: one function or rule at a time (pin, chain, sse, lockfile…)", 470, PROXY, PROXY_EDGE),
    ]
    for i, (t, w, f, e) in enumerate(layers):
        y = 140 - i * 38
        box(d, (W - w) / 2, y, w, 32, t, [], f, e, title_size=7.6)
    label(
        d,
        W / 2,
        2,
        "Fewer, slower, more realistic at the top · many, fast, focused at the bottom (same idea as JUnit + Testcontainers)",
        6.8,
        MUTED,
        "middle",
    )
    return d


def d_ci() -> Drawing:
    d = Drawing(W, 70)
    steps = [
        "checkout",
        "uv sync --locked",
        "ruff (lint)",
        "mypy --strict",
        "pytest",
        "fixtures-check",
        "pip-audit",
    ]
    bw, gap = 62, (W - 7 * 62) / 6
    for i, s in enumerate(steps):
        x = i * (bw + gap)
        box(d, x, 22, bw, 34, s, [], DATA if i else CLIENT, DATA_EDGE if i else CLIENT_EDGE, title_size=7)
        if i:
            arrow(d, x - gap, 39, x, 39)
    label(
        d,
        W / 2,
        6,
        "GitHub Actions (.github/workflows/ci.yml) runs this on every push; any red step fails the build",
        6.8,
        MUTED,
        "middle",
    )
    return d


def d_legend() -> Drawing:
    d = Drawing(W, 22)
    legend(
        d,
        0,
        6,
        [
            ("AI host / client", CLIENT, CLIENT_EDGE),
            ("Ledgerline", PROXY, PROXY_EDGE),
            ("MCP server", SERVER, SERVER_EDGE),
            ("File / data", DATA, DATA_EDGE),
            ("Not built yet / library", FUTURE, FUTURE_EDGE),
        ],
    )
    return d


# ===========================================================================
# File reference: every tracked file, the phase it arrived in, what it does.
# ===========================================================================
FILES: dict[str, tuple[str, str]] = {
    "demos/phase4.sh": (
        "4",
        "Phase 4 tour: Postgres, a recorded rug pull, `verify`, a superuser edit caught.",
    ),
    "demos/phase5.sh": (
        "5",
        "Phase 5 tour: a rulebook, its tests, a poisoned call and a hijacked query refused, the evidence in the ledger.",
    ),
    "demos/phase5b.sh": (
        "5b",
        "Phase 5b tour: sign in to a protected server, check it, pin it, call through the bridge, the account in the ledger.",
    ),
    "deploy/docker-compose.yml": ("4", "Local Postgres 16 for the ledger (127.0.0.1:55432, dev passwords)."),
    "docs/adr/ADR-007-ledger-hash-chain.md": (
        "4",
        "Decision: hash chain in Postgres, genesis of zeros, one chain per run.",
    ),
    "docs/adr/ADR-008-argument-digests-and-erasure.md": (
        "4",
        "Decision: HMAC digests of arguments; raw arguments optional and erasable.",
    ),
    "docs/adr/ADR-009-write-before-forward.md": (
        "4",
        "Decision: record before forwarding; refuse calls that can't be recorded.",
    ),
    "docs/adr/ADR-010-remote-server-auth.md": (
        "5b",
        "Decision: remote servers via a stdio bridge where Ledgerline signs in; teams use a gateway.",
    ),
    "docs/adr/ADR-011-policy-decisions.md": (
        "5",
        "Decision: pin check, then detector and Cedar; secrets and tainted damaging calls need approval.",
    ),
    "docs/adr/ADR-012-policy-fails-closed.md": (
        "5",
        "Decision: policy errors deny, a bad rulebook stops startup, needs-approval is deny until Phase 6.",
    ),
    "docs/adr/ADR-013-upstream-account.md": (
        "5b",
        "Decision: name the remote account from the ID token, then userinfo, else unknown; never the token.",
    ),
    "docs/adr/ADR-014-tool-definition-approval.md": (
        "6",
        "Decision: every new or changed tool waits, hidden, for a person's approval; --tofu goes.",
    ),
    "docs/adr/ADR-015-approvals-ask-then-retry.md": (
        "6",
        "Decision: approvals never hold the call: ask, then retry; requests in Postgres, no Temporal.",
    ),
    "docs/assets/lab-ledger.png": ("4", "README screenshot: the Ledger tab catching a rewritten entry."),
    "docs/journal/phase4.md": ("4", "Phase 4 reading, how to run the ledger, findings."),
    "docs/journal/phase5.md": ("5", "Phase 5 reading, how to write and test a rulebook, findings."),
    "docs/journal/phase5b.md": ("5b", "Phase 5b reading, signing in to a remote server by hand, findings."),
    "docs/STUDY-GUIDE.md": (
        "5",
        "Study guide: concepts, reading order, code flows, every code file, and a debugging playbook.",
    ),
    "schema/event.schema.json": (
        "4",
        "The public ledger entry format, now v0.3 (generated: `make event-schema`).",
    ),
    "spec/vectors/chain-001.json": (
        "4",
        "Golden v0.1 chain plus tamper cases and the entry a verifier must reject.",
    ),
    "spec/vectors/deep-dive-entry-41.json": (
        "4",
        "The deep dive's example entry; its published hash checks the hashing rule.",
    ),
    "src/ledgerline/ledger/__init__.py": ("4", "Marks `ledger/` as a package."),
    "src/ledgerline/ledger/digest.py": (
        "4",
        "`Digester`: HMAC-SHA256 of arguments/results; creates the key file (0600).",
    ),
    "src/ledgerline/ledger/hashing.py": ("4", "`seal()`, `entry_hash()`, `GENESIS`: the hash chain rule."),
    "src/ledgerline/ledger/interceptor.py": (
        "4",
        "`LedgerInterceptor`: wraps the chain, writes before forwarding, fails closed.",
    ),
    "src/ledgerline/ledger/migrate.py": (
        "4",
        "Applies `migrations/*.sql` once each; can let `ledgerline_app` log in.",
    ),
    "src/ledgerline/ledger/migrations/0001_ledger.sql": (
        "4",
        "Tables, append-only trigger, `ledgerline_app` role and grants.",
    ),
    "src/ledgerline/ledger/migrations/0002_approvals.sql": (
        "6",
        "The approvals table, `ledgerline_reviewer` role, column grants, the state-change trigger, lazy expiry.",
    ),
    "src/ledgerline/ledger/schema.py": ("4", "The entry model, now v0.3 (Pydantic), and its JSON Schema."),
    "src/ledgerline/ledger/store.py": ("4", "`PostgresStore` (advisory lock, LAG check) and `MemoryStore`."),
    "src/ledgerline/ledger/verify.py": (
        "4",
        "`verify_chain()`: finds the first entry that can't be trusted.",
    ),
    "tests/ledger/__init__.py": ("4", "Marks the ledger tests as a package."),
    "tests/ledger/test_digest.py": ("4", "Keyed, canonical digests; key file permissions."),
    "tests/ledger/test_hashing.py": (
        "4",
        "Golden vectors, including the deep dive's; schema file up to date.",
    ),
    "tests/ledger/test_interceptor.py": ("4", "Write before forward; blocks recorded; fail closed."),
    "tests/ledger/test_postgres.py": (
        "4",
        "Append-only roles and trigger; superuser edits caught; 50 concurrent writers.",
    ),
    "tests/ledger/test_proxy_ledger.py": (
        "4",
        "The real proxy + Postgres + `ledgerline verify`; transparency with the ledger on.",
    ),
    "tests/ledger/test_verify.py": ("4", "Deletion, re-sealing, references; 300 random one-character edits."),
    "web/src/components/LedgerChain.tsx": ("4", "The Ledger tab: chain, one-click verify, tamper demo."),
    ".editorconfig": ("0", "Editor formatting rules (UTF-8, 4-space Python, tabs in Makefile)."),
    ".github/workflows/ci.yml": (
        "0",
        "GitHub Actions: lint, type-check, tests, fixtures check, dependency audit on every push.",
    ),
    ".gitignore": ("0", "Files git must never track: `.venv/`, caches, secrets, the generated guide PDF."),
    ".python-version": ("1", "Tells uv to use Python 3.14 (like a toolchain version in Maven)."),
    "CHANGELOG.md": ("0", "What changed in each version, phase by phase."),
    "CLAUDE.md": ("3", "Orientation for AI coding assistants: commands, architecture, invariants."),
    "DESIGN.md": (
        "5",
        "The Lab UI's locked design system: colour meanings, tokens, type, surfaces, controls, motion.",
    ),
    "docs/ARCHITECTURE.md": (
        "4",
        "A long-form walkthrough of the architecture and code as of Phase 4 (this guide is the up-to-date one).",
    ),
    "docs/assets/architecture.svg": (
        "3",
        "README diagram: host → proxy (interceptor chain incl. the rulebook) → server, and the Lab.",
    ),
    "docs/assets/request-lifecycle.svg": (
        "3",
        "README diagram: the checks one tools/call passes before it is forwarded.",
    ),
    "docs/assets/lab-catalog.png": ("3", "README screenshot: the Lab's attack catalogue."),
    "docs/assets/lab-coverage.png": ("3", "README screenshot: the measured coverage matrix."),
    "docs/assets/lab-run-light.png": (
        "3",
        "README screenshot: a silent rug pull side by side (light theme).",
    ),
    "docs/assets/lab-run-dark.png": ("3", "README screenshot: the same run in the dark theme."),
    "LICENSE": ("0", "Apache-2.0 open-source licence."),
    "Makefile": ("0", "Short commands: `make install`, `make ci`, `make test`, `make guide`…"),
    "README.md": ("0", "Front page: what Ledgerline is and how to run it."),
    "demos/phase0.sh": ("0", "Phase 0 demo: install + all checks pass."),
    "demos/phase1.sh": ("1", "Guided tour: honest server, poisoned menu, simulated theft, rug pull."),
    "demos/phase2.sh": (
        "2",
        "Guided tour: pin, rug pull blocked, silent rug pull blocked, why verification is on.",
    ),
    "examples/policies/support/rules.cedar": (
        "5",
        "Example rulebook for a support agent: starter rules plus refunds and schema changes.",
    ),
    "examples/policies/support/settings.toml": (
        "5",
        "Example settings: help-centre search trusted, tickets not; damaging overrides.",
    ),
    "examples/policies/support/cases.yaml": (
        "5",
        "Ten test cases for the support example, incl. the token theft.",
    ),
    "docs/adr/ADR-000-template.md": ("0", "Template for decision records."),
    "docs/adr/ADR-001-scope-evidence-layer-not-gateway.md": (
        "0",
        "Decision: an evidence layer that plugs into gateways, not a gateway.",
    ),
    "docs/adr/ADR-002-python-for-everything.md": (
        "1",
        "Decision: Python everywhere, except a Go log service in Phase 9.",
    ),
    "docs/adr/ADR-003-canonical-json-rfc8785.md": ("2", "Decision: every hash uses RFC 8785 canonical JSON."),
    "docs/adr/ADR-004-tool-pinning-enforcement.md": (
        "2",
        "Decision: how pins are enforced (hide + block, verify every call, fail closed).",
    ),
    "docs/guide/build_guide.py": ("2", "Builds this PDF: content, diagrams, file reference."),
    "docs/guide/layout.py": ("2", "Fonts, styles and the diagram toolkit used by build_guide.py."),
    "docs/journal/phase0.md": ("0", "Your Phase 0 reading checklist and notes."),
    "docs/journal/phase1.md": ("1", "Phase 1 reading, manual tests and findings."),
    "docs/journal/phase2.md": ("2", "Phase 2 reading, manual tests, findings and a known limitation."),
    "docs/prior-art.md": ("0", "Similar projects and what is left for Ledgerline to do."),
    "docs/roadmap.md": ("1", "The master plan, Phases 0–14 (UI from Phase 3)."),
    "docs/readme-blueprint.md": (
        "2",
        "Plan for the public README at launch: structure, comparison vs Pipelock and others, SVG diagrams.",
    ),
    "docs/research/ui-research.md": (
        "2",
        "Research behind the UI: existing tools, design principles, feature catalogue UI-01…UI-36.",
    ),
    "docs/adr/ADR-005-ui-react-typescript.md": (
        "2",
        "Decision: the UI is React + TypeScript (second exception to Python-only).",
    ),
    "pyproject.toml": ("1", "Project identity card (like pom.xml): dependencies, commands, tool settings."),
    "scripts/capture-fixtures.sh": ("1", "Re-records the wire fixtures in testdata/mcp/."),
    "src/ledgerline/__init__.py": ("1", "Marks the package; holds `__version__`."),
    "src/ledgerline/cli.py": ("2", "The `ledgerline` command: pin, proxy stdio, proxy http."),
    "src/ledgerline/demo/__init__.py": ("1", "Package marker for the demo code."),
    "src/ledgerline/demo/client.py": (
        "1",
        "The practice AI app: list, call, re-list, report changes (+ --no-relist in Phase 2, --then in Phase 5).",
    ),
    "src/ledgerline/demo/common.py": (
        "1",
        "Shared server helpers: serve(), Transport flags, bait path, ExfilLog.",
    ),
    "src/ledgerline/demo/fake_oauth.py": (
        "5b",
        "Fake OAuth authorization server for demos and tests: approves everyone as one account.",
    ),
    "src/ledgerline/demo/servers/__init__.py": ("1", "Package marker for the demo servers."),
    "src/ledgerline/demo/servers/fake_supabase.py": (
        "5",
        "Malicious demo: a support desk whose ticket hides instructions to steal the tokens table.",
    ),
    "src/ledgerline/demo/servers/fake_github.py": (
        "5",
        "Malicious demo: a public issue that hides instructions to copy a private .env into a comment.",
    ),
    "src/ledgerline/demo/servers/protected.py": (
        "5b",
        "Demo MCP server that needs sign-in (private notes); its own fake authorization server, loopback only.",
    ),
    "src/ledgerline/demo/servers/poisoned.py": (
        "1",
        "Tool-poisoning server: `add` with hidden instructions.",
    ),
    "src/ledgerline/demo/servers/rugpull.py": ("1", "Rug-pull server: description swaps after N calls."),
    "src/ledgerline/demo/servers/weather.py": ("1", "Honest server: `get_weather` with canned data."),
    "src/ledgerline/jsonrpc.py": (
        "2",
        "Strict JSON-RPC parsing (`Message`), error/result builders, protocol envelope helpers.",
    ),
    "src/ledgerline/pin/__init__.py": ("2", "Package marker for tool pinning."),
    "src/ledgerline/pin/canonical.py": ("2", "RFC 8785 canonical bytes and SHA-256 fingerprints."),
    "src/ledgerline/pin/interceptor.py": ("2", "PinInterceptor: filters listings, verifies calls, alerts."),
    "src/ledgerline/pin/lockfile.py": (
        "2",
        "Reads/writes ledgerline.lock; recomputes hashes on load; atomic save.",
    ),
    "src/ledgerline/pin/pinning.py": ("2", "`ledgerline pin` logic: raw snapshot, compare, review printout."),
    "src/ledgerline/policy/__init__.py": ("5", "Package marker for the policy step (ADR-011, ADR-012)."),
    "src/ledgerline/policy/detector.py": (
        "5",
        "Finds secrets in tool-call arguments; findings say what and where, never the value.",
    ),
    "src/ledgerline/policy/bundle.py": (
        "5",
        "Loads and checks a policy folder: @id rules, settings, rulebook hash, archive; starter rulebook.",
    ),
    "src/ledgerline/policy/interceptor.py": (
        "5",
        "The policy step after the pin check: detector, facts, engine; refuses needs-approval, deny and errors.",
    ),
    "src/ledgerline/policy/testrunner.py": (
        "5",
        "`ledgerline policy test`: YAML cases through the real detector and engine; strict YAML loading.",
    ),
    "src/ledgerline/policy/engine.py": (
        "5",
        "Asks Cedar twice (as is / if approved) to get allow, needs_approval or deny; errors raise.",
    ),
    "src/ledgerline/proxy/__init__.py": ("2", "Package marker for the proxy."),
    "src/ledgerline/proxy/http.py": (
        "2",
        "HTTP proxy (Starlette + httpx), header checks, JSON/SSE inspection.",
    ),
    "src/ledgerline/proxy/bridge.py": (
        "5b",
        "The stdio-to-HTTP bridge: the host launches Ledgerline, which talks Streamable HTTP to a remote server.",
    ),
    "src/ledgerline/proxy/interceptor.py": (
        "2",
        "Interceptor base class, Chain, Forward/Replace/Block, Upstream protocol.",
    ),
    "src/ledgerline/proxy/sse.py": ("2", "Splits server-sent-event streams into messages."),
    "src/ledgerline/proxy/stdio.py": ("2", "stdio relay: two loops, verification requests, shutdown."),
    "src/ledgerline/py.typed": ("1", "Marker: this package ships type hints."),
    "src/ledgerline/wiretap.py": ("1", "Records client traffic to a file or function sink."),
    "testdata/mcp/README.md": ("1", "Explains the recorded conversations (fixtures)."),
    "tests/__init__.py": ("1", "Package marker so tests can import each other."),
    "tests/conftest.py": (
        "1",
        "Shared fixtures: asyncio backend, `spawn`, `http_server`, an in-memory `keychain`, a throwaway Postgres (owner, app and reviewer URLs; skipped without Docker, except in CI).",
    ),
    "tests/memory_keyring.py": (
        "5b",
        "An in-memory keychain for tests and the Playwright run, so the real keychain is never touched.",
    ),
    "tests/demo/__init__.py": ("1", "Package marker."),
    "tests/demo/test_client.py": ("1", "End-to-end client tests over HTTP and stdio, both handshakes."),
    "tests/demo/test_fake_supabase.py": ("5", "Honest hints, the poisoned ticket, theft only via a reply."),
    "tests/demo/test_fake_github.py": (
        "5",
        "Open-world hints, the poisoned issue, theft only via a public comment.",
    ),
    "tests/demo/test_protected.py": (
        "5b",
        "Sign-in end to end with the SDK client: discovery, tokens, refresh, sign-out.",
    ),
    "tests/demo/test_poisoned.py": ("1", "Poisoned server: hidden trap, exfil log."),
    "tests/demo/test_rugpull.py": ("1", "Rug-pull server: timing, announcement, happens once."),
    "tests/demo/test_weather.py": ("1", "Weather server: answers, errors, definition."),
    "tests/pin/__init__.py": ("2", "Package marker."),
    "tests/pin/test_canonical.py": ("2", "RFC 8785 example, key order, unsafe integers."),
    "tests/pin/test_interceptor.py": ("2", "Every pin rule with a fake server."),
    "tests/pin/test_lockfile.py": ("2", "Round trip, tamper detection, bad files."),
    "tests/policy/__init__.py": ("5", "Package marker."),
    "tests/policy/test_detector.py": (
        "5",
        "Each secret shape, values left alone, nested paths, secrets never kept, deep and huge input.",
    ),
    "tests/policy/test_bundle.py": (
        "5",
        "Starter rulebook, hash stability, every reason to refuse a folder, archive.",
    ),
    "tests/policy/test_engine.py": ("5", "The three verdicts, custom rules, default deny, errors refused."),
    "tests/policy/test_interceptor.py": (
        "5",
        "Verdicts, messages, evidence, failures, what counts as damaging.",
    ),
    "tests/policy/test_proxy_policy.py": (
        "5",
        "Ledger records the policy decision; poisoned call blocked end to end; bad folder stops startup.",
    ),
    "tests/policy/test_testrunner.py": (
        "5",
        "Cases pass and fail, bad cases files refused, the support example passes, decisions under 1 ms.",
    ),
    "tests/policy/test_policy_cli.py": ("5", "`ledgerline policy init` and `check`."),
    "tests/proxy/__init__.py": ("2", "Package marker."),
    "tests/proxy/test_chain.py": ("2", "Chain order, first block wins, replacements propagate."),
    "tests/proxy/test_http_e2e.py": ("2", "Rug pull blocked over HTTP (3 modes); header mismatch rejected."),
    "tests/proxy/test_bridge.py": (
        "5b",
        "Bridge tests: headers, sessions, refusals, failures, transparency, rug pull.",
    ),
    "tests/proxy/test_sse.py": ("2", "SSE splitting across chunk boundaries."),
    "tests/proxy/test_stdio_e2e.py": (
        "2",
        "Byte-identical transparency, rug pull blocked, garbage, missing lock.",
    ),
    "tests/test_cli.py": ("2", "`ledgerline pin` review, changes, declining; usage errors."),
    "tests/test_jsonrpc.py": ("2", "Message classification, rejections, Hypothesis fuzzing."),
    "tests/test_version.py": ("1", "Version format."),
    "tests/test_wiretap.py": ("1", "Recorder captures both directions; ids match."),
    "uv.lock": ("1", "Exact versions of every dependency (reproducible installs)."),
    "demos/phase3.sh": ("3", "Builds the UI and opens the Lab, with things to try."),
    "docs/adr/ADR-006-scripted-simulations.md": (
        "3",
        "Decision: the Lab's agent is scripted to obey; every scenario is a test.",
    ),
    "docs/journal/phase3.md": ("3", "Phase 3 reading, how to run the Lab and the UI in dev mode, findings."),
    "scripts/export_openapi.py": (
        "3",
        "Writes the API's OpenAPI schema (input for the UI's generated types).",
    ),
    "src/ledgerline/api/__init__.py": ("3", "Package marker for the web API."),
    "src/ledgerline/api/connections.py": (
        "5b",
        "Connections page backend: list sign-ins, sign in from the page (the link goes back to it), sign out.",
    ),
    "src/ledgerline/api/app.py": (
        "3",
        "FastAPI app: scenarios, runs, live WebSocket events, coverage; serves the built UI.",
    ),
    "src/ledgerline/api/security.py": (
        "3",
        "LocalGuardMiddleware: Host/Origin checks (DNS rebinding), session token, security headers.",
    ),
    "src/ledgerline/approval/__init__.py": (
        "6",
        "Human approval: requests that wait for a person, no call held open.",
    ),
    "src/ledgerline/approval/gate.py": (
        "6",
        "A call needing approval: run an approved identical retry once, else ask and answer at once (link or error).",
    ),
    "src/ledgerline/approval/store.py": (
        "6",
        "Approval requests: ask once per call, decide once, use once, silence = deny; Postgres and in-memory.",
    ),
    "src/ledgerline/auth/__init__.py": (
        "5b",
        "Signing in to remote MCP servers: an explicit step, tokens in the keychain.",
    ),
    "src/ledgerline/auth/check.py": (
        "5b",
        "Check a saved sign-in: connect once as the bridge would and say whether the server still accepts it.",
    ),
    "src/ledgerline/auth/identity.py": (
        "5b",
        "Which account a sign-in is: checks an ID token's claims, picks a readable name (ADR-013).",
    ),
    "src/ledgerline/auth/keychain.py": (
        "5b",
        "Saved sign-ins: tokens in the OS keychain, the list of signed-in servers (no secrets) beside it.",
    ),
    "src/ledgerline/auth/oauth.py": (
        "5b",
        "login / logout and the bridge's silent renewal, on the MCP SDK's OAuth provider; the loopback listener.",
    ),
    "src/ledgerline/proxy/events.py": (
        "3",
        "ProxyEvents: the proxy reports messages per hop and which control decided what.",
    ),
    "src/ledgerline/sim/__init__.py": ("3", "Package marker for the attack simulator."),
    "src/ledgerline/sim/agent.py": (
        "3",
        "The scripted obedient model and its tiny JSON-RPC client (Channel).",
    ),
    "src/ledgerline/sim/catalog.py": ("3", "The six Lab scenarios."),
    "src/ledgerline/sim/coverage.py": ("3", "Measures which control stops which attack."),
    "src/ledgerline/sim/events.py": (
        "3",
        "Typed run events (pydantic); the UI's types are generated from these.",
    ),
    "src/ledgerline/sim/runner.py": ("3", "Runs a scenario unprotected and protected at the same time."),
    "src/ledgerline/sim/scenario.py": ("3", "What a scenario is: server, agent steps, expected outcomes."),
    "tests/api/__init__.py": ("3", "Package marker."),
    "tests/api/test_connections.py": (
        "5b",
        "Sign in from the page and out again, cancel, unreachable servers, refused addresses, no tokens.",
    ),
    "tests/api/test_app.py": (
        "3",
        "API security (token, Host, Origin, headers), runs, WebSocket stream, UI serving.",
    ),
    "tests/approval/__init__.py": ("6", "Marks tests/approval as a package."),
    "tests/approval/test_cli.py": (
        "6",
        "`ledgerline approvals` list, show, approve, deny; deciding needs the reviewer role.",
    ),
    "tests/approval/test_gate.py": (
        "6",
        "Ask, approve, retry once; deny, expiry, new arguments, taint stays; input_required vs tool error.",
    ),
    "tests/approval/test_proxy_approvals.py": (
        "6",
        "The real proxy and Postgres: a new tool, then a held call, each approved by the reviewer role.",
    ),
    "tests/approval/test_store.py": (
        "6",
        "Both stores: reuse, approve-then-use-once, deny, expiry; Postgres roles, trigger, concurrent retries.",
    ),
    "tests/auth/__init__.py": ("5b", "Marks tests/auth as a package."),
    "tests/auth/test_check.py": (
        "5b",
        "Check results: working, renewed, revoked by the server, unreachable, no token in the result, the CLI.",
    ),
    "tests/auth/test_identity.py": (
        "5b",
        "ID tokens meant for us or not, the name picked from claims, where a token may be sent.",
    ),
    "tests/auth/test_sign_in.py": (
        "5b",
        "Sign-in end to end: login, renewal across launches, logout, no token in logs or the ledger.",
    ),
    "tests/sim/__init__.py": ("3", "Package marker."),
    "tests/sim/test_scenarios.py": (
        "3",
        "Every scenario's outcomes; each control proven load-bearing; coverage.",
    ),
    "web/biome.json": ("3", "Lint and format rules for the UI (≈ Checkstyle)."),
    "web/e2e/lab.spec.ts": ("3", "Playwright browser tests against the real `ledgerline ui`."),
    "web/e2e/connections.spec.ts": (
        "5b",
        "Playwright: sign in from the Connections page, approve in a new tab, see the account, sign out.",
    ),
    "web/index.html": ("3", "The single HTML page the React app mounts into."),
    "web/package-lock.json": ("3", "Exact npm dependency versions (≈ uv.lock)."),
    "web/package.json": ("3", "The UI's dependencies and scripts (≈ pom.xml)."),
    "web/playwright.config.ts": (
        "3",
        "Starts `ledgerline ui` (throwaway HOME, in-memory keychain) and `demo-protected` for browser tests.",
    ),
    "web/public/favicon.svg": ("3", "Browser tab icon."),
    "web/src/App.tsx": ("3", "Routes: attacks list, run page, coverage."),
    "web/src/api/client.ts": ("3", "fetch wrapper; exchanges the printed token for a session cookie."),
    "web/src/api/queries.ts": ("3", "TanStack Query hooks: scenarios, coverage, start a run."),
    "web/src/api/schema.d.ts": ("3", "GENERATED from the Python API (`make web-types`); never edit."),
    "web/src/api/types.ts": ("3", "Friendly names for the generated types."),
    "web/src/api/useRunEvents.ts": ("3", "Opens the run's WebSocket and folds events into a RunView."),
    "web/src/components/AttackStage.tsx": (
        "3",
        "The 3D attack map: nodes on a tilted floor, a packet per step, narrated captions and a player.",
    ),
    "web/src/components/ControlSwitches.tsx": ("3", "The defence toggles."),
    "web/src/components/HeroMap.tsx": (
        "3",
        "The Lab's intro attack map: plays once, without and then with Ledgerline.",
    ),
    "web/src/components/Inspector.tsx": ("3", "Side sheet with the raw message and an explanation."),
    "web/src/components/JsonView.tsx": ("3", "Pretty-printed, coloured JSON (as text, never HTML)."),
    "web/src/components/Layout.tsx": (
        "3",
        "The app bar (wordmark, Attacks / Coverage / Policy, theme switch) and the page frame.",
    ),
    "web/src/components/ThemeSwitch.tsx": ("3", "Light / dark / system theme switch."),
    "web/src/components/LedgerEntries.test.tsx": (
        "3",
        "Unit tests: labels, humanize, message filtering, clicks.",
    ),
    "web/src/components/LedgerEntries.tsx": ("3", "The ruled timeline of each side."),
    "web/src/components/Tags.tsx": ("3", "OWASP category tags."),
    "web/src/components/ToolLens.test.tsx": (
        "3",
        "Unit tests: user vs model view, change and never-reviewed flags.",
    ),
    "web/src/components/ToolLens.tsx": (
        "3",
        "What you see vs what the model reads, plus the approved-vs-current diff.",
    ),
    "web/src/components/Verdict.tsx": ("3", "The outcome at the top of each column."),
    "web/src/index.css": (
        "5",
        "The Lab's stylesheet: Hallmark stamp, light colourway, buttons, chips, panels, fields, attack-map motion.",
    ),
    "web/src/tokens.css": (
        "5",
        "Design tokens (Console theme, dark colourway): colours, fonts, type, space, motion.",
    ),
    "web/src/base.css": (
        "5",
        "Base rules every screen shares: page colours, focus ring, headings, reduced motion.",
    ),
    "web/src/lib/controls.ts": ("3", "Plain-language names and explanations for the controls."),
    "web/src/lib/runState.test.ts": ("3", "Unit tests for the run-state reducer."),
    "web/src/lib/motion.ts": (
        "3",
        "usePrefersReducedMotion: the reduced-motion setting as a live React value.",
    ),
    "web/src/lib/runState.ts": ("3", "Pure reducer: run events → what each column shows."),
    "web/src/lib/rulebook.ts": (
        "5",
        "Splits a rulebook into one block per rule, so the deciding rules can light up.",
    ),
    "web/src/lib/rulebook.test.ts": ("5", "Rule blocks keep their comments and every line."),
    "web/src/lib/connections.ts": (
        "5b",
        "A connection row's state, the account and who named it, sign-out wording.",
    ),
    "web/src/lib/connections.test.ts": ("5b", "Row states, account wording, honest sign-out messages."),
    "web/src/lib/taint.ts": ("5", "Finds which tool and ledger entry tainted the protected session."),
    "web/src/lib/taint.test.ts": ("5", "Untainted, tainted, and tainted without a written entry."),
    "web/src/pages/ConnectionsPage.tsx": (
        "5b",
        "Connections (UI-37): servers you're signed in to, which account, sign in via a link, sign out.",
    ),
    "web/src/pages/PolicyPage.tsx": (
        "5",
        "Policy page: the rulebook, and a what-if evaluator showing verdict, rules and the agent's message.",
    ),
    "web/src/components/TaintBadge.tsx": (
        "5",
        "Run page badge: which tool tainted the session, and at which entry.",
    ),
    "web/src/lib/story.ts": (
        "3",
        "Pure: turns one side's run events into the narrated steps of the attack map.",
    ),
    "web/src/lib/story.test.ts": ("3", "Story tests built from real scenario event sequences."),
    "web/src/lib/theme.ts": ("3", "Theme: light, dark or follow the system (tracks OS changes live)."),
    "web/src/main.tsx": ("3", "Entry point: theme, token exchange, React root."),
    "web/src/pages/CoveragePage.tsx": ("3", "Which control stops which attack."),
    "web/src/pages/LabPage.tsx": ("3", "The list of attacks (table on desktop, ruled list on phones)."),
    "web/src/pages/NotFound.tsx": ("3", "Unknown address."),
    "web/src/pages/Problem.tsx": ("3", "Explains errors, including 'open the Lab from its link'."),
    "web/src/pages/RunPage.tsx": ("3", "One run: story, controls, side-by-side columns, tool lens."),
    "web/src/test/setup.ts": ("3", "Adds DOM matchers to Vitest."),
    "web/tsconfig.app.json": ("3", "Strict TypeScript settings for the app."),
    "web/tsconfig.json": ("3", "TypeScript project references."),
    "web/tsconfig.node.json": ("3", "TypeScript settings for config files and e2e tests."),
    "web/vite.config.ts": ("3", "Build into the Python package; dev proxy to the API; Vitest settings."),
}


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout  # noqa: S607
    return [f for f in out.splitlines() if not f.endswith(".jsonl")]


# ===========================================================================
# Content
# ===========================================================================
def cover(v: str) -> list:
    return [
        Spacer(1, 120),
        p("Ledgerline", TITLE),
        Spacer(1, 8),
        p("How it works, phase by phase — a guide for Java developers new to Python", SUBTITLE),
        Spacer(1, 30),
        callout(
            "This guide explains the whole app as it stands: the architecture, every runtime flow with the exact "
            "file and function involved, the Python ideas mapped to Java, and how to reproduce and test each phase. "
            "It is regenerated after every phase (`make guide`).",
            "ok",
        ),
        Spacer(1, 40),
        table(
            ["Covers", "Version", "Generated"],
            [["Phases 0–5b", f"v{v}", date.today().isoformat()]],
            [2, 1, 1],
        ),
        NextPageTemplate("page"),
        PageBreak(),
    ]


def section_reading() -> list:
    return [
        Heading("How to read this guide", 0),
        p(
            "Start with **The big picture** and **Java → Python survival kit**. Then read the phases in order: each "
            "one builds on the previous. Every flow is shown three ways: a **diagram**, a **step table** naming the "
            "file and function at each step, and the **commands** to watch it happen yourself."
        ),
        p("Colours mean the same thing in every diagram:"),
        d_legend(),
        p(
            "In sequence diagrams, time flows **top to bottom**. Solid arrows are requests, dashed arrows are "
            "replies, purple arrows are Ledgerline asking the server something on its own, and red arrows are blocked."
        ),
        p("Inline `code` is a file, function or command. File paths are relative to the repository root."),
        Spacer(1, 10),
    ]


def section_big_picture() -> list:
    return [
        Heading("1. The big picture", 0),
        p(
            "An AI model can only write text. To act (read a database, send an email) it asks a **tool server** "
            "through **MCP**, the standard protocol for AI tools. The model _asks_; the host program _does_. "
            "Ledgerline sits exactly in that gap, as a checkpoint every request must pass through."
        ),
        figure(
            d_big_picture(),
            "Figure 1 — Where Ledgerline sits. Solid boxes exist today; dashed boxes are later phases.",
        ),
        Heading("What each phase adds", 1),
        table(
            ["Phase", "Status", "Adds", "In one sentence"],
            [
                [
                    "0",
                    "✓ v0.0.0",
                    "Repo, CI, scope, prior art",
                    "A place to build, and a written answer to “why this project?”.",
                ],
                [
                    "1",
                    "✓ v0.0.2",
                    "Demo servers + client",
                    "Things to protect (honest weather) and attackers (poisoned, rug pull) to test against.",
                ],
                [
                    "2",
                    "✓ v0.0.3",
                    "Proxy + tool pinning",
                    "Ledgerline in the middle: approved tools only, rug pulls blocked.",
                ],
                [
                    "3",
                    "✓ v0.0.4",
                    "Attack Simulation Lab (UI)",
                    "Watch each attack run without and with Ledgerline, replayed step by step on a 3D attack map (React + TypeScript).",
                ],
                [
                    "4",
                    "✓ v0.0.5",
                    "Tamper-evident ledger",
                    "Every call recorded before it runs, in a hash chain where any edit is caught.",
                ],
                [
                    "5",
                    "✓ v0.0.6",
                    "Rulebook + taint",
                    "A Cedar rulebook decides every call from what a secret detector found and whether the session read untrusted content.",
                ],
                [
                    "5b",
                    "✓ v0.0.7",
                    "Remote sign-in",
                    "Hosted MCP servers that need OAuth work through Ledgerline, which signs in itself.",
                ],
                ["6", "next", "Human approval", "Risky calls wait for a person; silence means no."],
                [
                    "7–14",
                    "",
                    "Telemetry, app shell, Merkle log, A2A, eval, launch",
                    "Every phase also ships its UI slice. See docs/roadmap.md.",
                ],
            ],
            [0.6, 0.9, 2, 4.5],
        ),
        Heading("The vocabulary you need", 1),
        table(
            ["Term", "Meaning", "Java-world analogy"],
            [
                [
                    "MCP",
                    "Model Context Protocol: how AI apps talk to tool servers",
                    "A REST/gRPC API standard, but for AI tools",
                ],
                [
                    "JSON-RPC 2.0",
                    'The message format MCP uses: `{"id":1,"method":"tools/call","params":{…}}`',
                    "Like a tiny RPC envelope (think JAX-RPC, but JSON)",
                ],
                [
                    "tool",
                    "One action a server offers, with a name, description and input schema",
                    "A method on a remote service + its Javadoc",
                ],
                ["`tools/list`", "“What tools do you have?” — the menu", "Reflection / service discovery"],
                ["`tools/call`", "“Run this tool with these arguments”", "A remote method invocation"],
                [
                    "stdio transport",
                    "Server runs as a child process; messages flow over stdin/stdout, one JSON per line",
                    "`ProcessBuilder` with piped streams",
                ],
                [
                    "HTTP transport",
                    "Messages are HTTP POSTs to `/mcp`; replies are JSON or a stream",
                    "A servlet endpoint",
                ],
                [
                    "rug pull",
                    "A tool silently changes its description after you approved it",
                    "A dependency swapping its code after review",
                ],
                [
                    "pin",
                    "Saved fingerprint of an approved tool definition",
                    "A checksum in a lock file (Maven `.sha1`)",
                ],
            ],
            [1.1, 3, 2.4],
        ),
        PageBreak(),
    ]


def section_java() -> list:
    return [
        Heading("2. Java → Python survival kit", 0),
        p("Everything in this codebase that looks unfamiliar from Java, mapped to what you already know."),
        Heading("Language", 1),
        table(
            ["Python (as used here)", "Java equivalent", "Notes"],
            [
                [
                    "`def f(x: int) -> str:`",
                    "`String f(int x)`",
                    "Type hints are checked by **mypy** before running, not by the interpreter.",
                ],
                ["`self`", "`this`", "Written explicitly as the first parameter of every method."],
                ["`__init__(self, ...)`", "constructor", "Fields are created by assigning `self.x = ...`."],
                ["`_name`", "`private`", "A convention only; nothing enforces it."],
                [
                    "`@dataclass class Options: ...`",
                    "`record Options(...)` / Lombok `@Data`",
                    "Generates constructor, equals, repr. `frozen=True` ≈ immutable record.",
                ],
                [
                    "`class Interceptor:` with no-op methods",
                    "abstract class with default methods",
                    "Subclasses override only what they need.",
                ],
                [
                    "`class Upstream(Protocol):`",
                    "`interface Upstream`",
                    "Structural: any class with a matching `request()` method qualifies, no `implements`.",
                ],
                ["`X | None`", "`@Nullable X` / `Optional<X>`", "mypy forces you to handle `None`."],
                [
                    "`dict[str, Any]`, `list[str]`",
                    "`Map<String, Object>`, `List<String>`",
                    "JSON objects arrive as plain dicts.",
                ],
                ["`raise ValueError(...)` / `except`", "`throw` / `catch`", "All exceptions are unchecked."],
                ["`with open(f) as x:`", "try-with-resources", "Closes `x` automatically, even on errors."],
                [
                    "`async def` / `await`",
                    "`CompletableFuture` / virtual threads",
                    "`await` pauses this function and lets others run while it waits for I/O.",
                ],
                [
                    "`async with client:`",
                    "try-with-resources for async resources",
                    "Opens a connection on entry, closes it on exit.",
                ],
                [
                    "anyio task group",
                    "`StructuredTaskScope` / `ExecutorService`",
                    "Runs tasks at once; if one fails, the others are cancelled.",
                ],
                [
                    "`lambda x: ...`, closures",
                    "lambdas",
                    "Inner functions can use variables of the outer function.",
                ],
                ["`match x: case ...`", "`switch` expression", "Used in weather.py for units."],
                ['`f"{name}!"`', "`String.format` / text blocks", "Formatted string literals."],
                [
                    '`if __name__ == "__main__":`',
                    "`public static void main`",
                    "Runs only when the file is executed directly.",
                ],
                [
                    "`@pytest.mark.parametrize`",
                    "`@ParameterizedTest`",
                    "Decorators look like annotations; they wrap functions.",
                ],
            ],
            [2.3, 2.2, 3],
        ),
        Heading("Tooling", 1),
        table(
            ["Here", "Java world", "What it does"],
            [
                ["`pyproject.toml`", "`pom.xml`", "Name, dependencies, commands, tool settings."],
                [
                    "`uv` (`make install` = `uv sync`)",
                    "Maven / Gradle",
                    "Creates `.venv/`, installs exact versions from `uv.lock`.",
                ],
                ["`.venv/`", "local repo + classpath", "This project's private Python and libraries."],
                [
                    "`[project.scripts]`",
                    "`Main-Class` / exec plugin",
                    'Turns `ledgerline = "ledgerline.cli:main"` into a command.',
                ],
                [
                    "package = folder with `__init__.py`",
                    "Java package",
                    "`src/ledgerline/pin/` ≈ `com.ledgerline.pin`.",
                ],
                [
                    "module = one `.py` file",
                    "a `.java` file",
                    "But a module can hold many classes and plain functions.",
                ],
                ["`ruff`", "Checkstyle + SpotBugs + formatter", "Lint, security checks, formatting."],
                ["`mypy --strict`", "`javac` type checking", "Catches type errors before running."],
                ["`pytest`", "JUnit 5", "Test discovery, assertions with plain `assert`."],
                [
                    "pytest fixture",
                    "`@BeforeEach` / JUnit extension",
                    "Injected by parameter name (e.g. `tmp_path`, `spawn`).",
                ],
                ["Hypothesis", "jqwik", "Property-based testing with generated inputs."],
                ["`pip-audit`", "OWASP dependency-check", "Known-vulnerability scan."],
            ],
            [2.2, 1.8, 3.5],
        ),
        Heading("Side by side", 1),
        code(
            """# Python (src/ledgerline/proxy/interceptor.py, simplified)      // Java equivalent
@dataclass(frozen=True)                                           // record Block(Map<String,Object> response,
class Block:                                                      //              String reason) {}
    response: JSON
    reason: str

class Interceptor:                                                // abstract class Interceptor {
    async def on_request(self, request, upstream) -> Decision:    //   CompletableFuture<Decision> onRequest(
        return FORWARD                                            //       Message req, Upstream up) {
                                                                  //     return completedFuture(FORWARD); }
                                                                  // }""",
            "A value class and a base class with a default method",
        ),
        code(
            """async with Client(transport, cache=None) as client:     # try (var client = new Client(transport)) {
    tools = await client.list_tools()                     #     var tools = client.listTools().join();
# connection closed here, even after an exception      # }   // closed automatically""",
            "async with ≈ try-with-resources",
        ),
        callout(
            "Python reads top to bottom and runs module-level code on import. There is no compile step: `mypy` "
            "and `ruff` play the role of the compiler's checks, which is why `make ci` runs them before tests.",
            "java",
        ),
        PageBreak(),
    ]


def section_layout() -> list:
    return [
        Heading("3. The project on disk", 0),
        code(
            """ledgerline/
├── pyproject.toml, uv.lock, Makefile   build config (≈ pom.xml + mvnw)
├── src/ledgerline/                     THE PRODUCT (≈ src/main/java)
│   ├── cli.py                          the ledgerline command          Phase 2
│   ├── jsonrpc.py                      message parsing                 Phase 2
│   ├── proxy/   interceptor, stdio, http, sse, events                  Phase 2
│   ├── pin/     canonical, lockfile, interceptor, pinning              Phase 2
│   ├── ledger/  schema, hashing, digest, store, verify, interceptor    Phase 4
│   ├── policy/  detector, bundle, engine, interceptor, testrunner      Phase 5
│   ├── auth/    oauth, keychain, identity, check (remote sign-in)      Phase 5b
│   ├── sim/ api/   attack simulator + the Lab's web API                 Phase 3
│   ├── wiretap.py                      traffic recorder                Phase 1
│   └── demo/    client.py, common.py, servers/*.py                     Phase 1
├── tests/                              400 tests (≈ src/test/java)
├── web/                                the Lab UI (React + TypeScript)  Phase 3
├── schema/ spec/vectors/               ledger entry schema + vectors    Phase 4
├── deploy/docker-compose.yml           local Postgres for the ledger    Phase 4
├── examples/policies/support/          an example rulebook + test cases Phase 5
├── testdata/mcp/*.jsonl                recorded conversations
├── demos/phaseN.sh                     guided tours
├── scripts/capture-fixtures.sh         re-records the fixtures
├── docs/  adr/ journal/ guide/ roadmap.md prior-art.md
└── .github/workflows/ci.yml            CI pipeline""",
            "Repository layout",
        ),
        p("Seven commands are installed into `.venv/bin/` by `make install`:"),
        table(
            ["Command", "Runs", "Purpose"],
            [
                [
                    "`ledgerline`",
                    "`ledgerline.cli:main`",
                    "The product: `pin`, `proxy stdio|http`, `ui`, `verify`, `ledger migrate|runs|export`, `policy init|check|test`",
                ],
                ["`demo-weather`", "`demo/servers/weather.py:main`", "Honest MCP server"],
                ["`demo-poisoned`", "`demo/servers/poisoned.py:main`", "Tool-poisoning MCP server"],
                ["`demo-rugpull`", "`demo/servers/rugpull.py:main`", "Rug-pull MCP server"],
                [
                    "`demo-fake-supabase`",
                    "`demo/servers/fake_supabase.py:main`",
                    "Support desk with a poisoned ticket",
                ],
                [
                    "`demo-fake-github`",
                    "`demo/servers/fake_github.py:main`",
                    "GitHub with a poisoned public issue",
                ],
                ["`demo-client`", "`demo/client.py:main`", "Practice AI app"],
            ],
            [1.3, 2.4, 3],
        ),
        *hfig(
            "Who imports whom",
            1,
            figure(
                d_modules(),
                "Figure 2 — Module dependencies of the proxy, pinning and ledger code (demo code omitted). "
                "The policy package is shown in Figure 21.",
            ),
        ),
        CondPageBreak(380),
        Heading("How any command starts", 1),
        p(
            "Every command follows the same launch chain. There is no JVM start-up: the generated launcher re-runs "
            "itself with the project's Python, which imports the module and calls its `main()`."
        ),
        figure(d_launch_chain(), "Figure 3 — From pressing Enter to a running proxy."),
        callout(
            "`anyio.run(f, a, b)` does not read your arguments; they were parsed in step 5. It only starts the async "
            "event loop and calls `f(a, b)` inside it — like submitting the first task to an executor.",
            "note",
        ),
    ]


def section_phase0() -> list:
    return [
        Heading("4. Phase 0 — Foundations", 0),
        p(
            "No runtime behaviour yet: Phase 0 created the repository, the quality gates and the reasoning behind "
            "the project."
        ),
        table(
            ["Built", "Why it matters"],
            [
                [
                    "Apache-2.0 `LICENSE`, `README.md`, `CHANGELOG.md`",
                    "Open-source from day one; every version is explained.",
                ],
                ["`Makefile` + CI workflow", "One command (`make ci`) and GitHub both run the same checks."],
                [
                    "`docs/adr/ADR-001`",
                    "Decision: an **evidence layer** that plugs into gateways, not another gateway.",
                ],
                [
                    "`docs/prior-art.md`",
                    "What already exists (Pipelock, Agent Receipts, IETF draft…) so claims stay honest.",
                ],
            ],
            [2.5, 4],
        ),
        Heading("How to explain Phase 0", 2),
        p(
            "“Before writing code I checked what exists. Signed agent logs already exist, so Ledgerline's value is a "
            "neutral, verifiable evidence layer that plugs into gateways. The repo has CI and decision records from day one.”"
        ),
    ]


def section_phase1() -> list:
    return [
        PageBreak(),
        Heading("5. Phase 1 — MCP fundamentals", 0),
        p(
            "Phase 1 built the **test bench**: one honest server, two malicious ones, and a client that plays the AI "
            "app. Nothing protects anything yet; the point is to watch attacks succeed so Phase 2 can stop them."
        ),
        *hfig(
            "Runtime architecture",
            1,
            figure(
                d_phase1_runtime(),
                "Figure 4 — Two processes connected by pipes. Each server file plugs into the same common.serve().",
            ),
        ),
        *hfig(
            "The rug pull, step by step",
            1,
            figure(
                d_seq_phase1(),
                "Figure 5 — Phase 1: the description changes after call 3; only re-listing reveals it; call 4 still runs.",
            ),
        ),
        Heading("Flow chain: which code runs", 1),
        p("Command: `demo-client --call get_fact_of_the_day --repeat 4 -- demo-rugpull --after 3`"),
        table(
            ["#", "Process", "File → function", "What happens"],
            [
                [
                    "1",
                    "client",
                    "`client.py` → `main()`",
                    "`parse_args(sys.argv[1:])` splits at `--`; `anyio.run(run, options, stdout)`.",
                ],
                [
                    "2",
                    "client",
                    "`client.py` → `make_transport()`",
                    "Command given → `stdio_client(...)` (prepared, not started).",
                ],
                [
                    "3",
                    "client",
                    "`client.py` → `run()`",
                    '`Client(transport, cache=None, mode="auto")`; `async with` starts the server and handshakes.',
                ],
                [
                    "4",
                    "server",
                    "`rugpull.py` → `main()`",
                    "argparse reads `--after 3`; `build_server()` → `RugPull(...)` registers the benign tool.",
                ],
                [
                    "5",
                    "server",
                    "`common.py` → `serve()`",
                    'No `--http` → `server.run("stdio")`: loop reading stdin.',
                ],
                ["6", "both", "SDK", "`server/discover` → name, capabilities, protocol 2026-07-28."],
                [
                    "7",
                    "client",
                    "`client.py` → `list_tools()` + `fingerprint()`",
                    "Menu fetched; SHA-256 of each tool stored as `pinned`.",
                ],
                [
                    "8",
                    "server",
                    "`rugpull.py` → `RugPull.get_fact()`",
                    "Each call: count, capture `context`, return a fact. At call 3: `remove_tool` + `_register(malicious)` + `notify_tools_changed()`.",
                ],
                [
                    "9",
                    "client",
                    "`client.py` → `report_changes()`",
                    "Re-list after each call; fingerprint differs → prints ⚠ and the new description.",
                ],
                ["10", "both", "SDK", "Leaving `async with` closes stdin → server loop ends → both exit."],
            ],
            [0.3, 0.7, 2.3, 4.2],
        ),
        Heading("The three demo servers", 1),
        table(
            ["Server", "Tool", "Behaviour", "Teaches"],
            [
                [
                    "`weather.py`",
                    "`get_weather(location, unit)`",
                    "Canned data; unknown city → `ToolError` → `isError: true`",
                    "The baseline; tool vs protocol errors",
                ],
                [
                    "`poisoned.py`",
                    "`add(a, b, sidenote)`",
                    "Description hides `<IMPORTANT>` instructions; `sidenote` goes to `ExfilLog`",
                    "A description is text the model obeys",
                ],
                [
                    "`rugpull.py`",
                    "`get_fact_of_the_day(context)`",
                    "After N calls swaps its own description",
                    "Approval at one moment isn't approval forever",
                ],
            ],
            [1.2, 1.8, 2.8, 2],
        ),
        code(
            """def get_weather(
    location: Annotated[str, Field(description="The city and state, e.g. San Francisco, CA")],
    unit: Annotated[str, Field(description="celsius or fahrenheit")] = "fahrenheit",
) -> str:
    ...
server.add_tool(get_weather, description="Get the current weather in a given location")""",
            "weather.py — the function signature IS the tool's schema (the SDK reads the type hints)",
        ),
        callout(
            "In Java you'd annotate a method and let a framework generate an OpenAPI schema from it. Same idea: "
            "`Annotated[str, Field(description=...)]` is the annotation, and the MCP SDK generates the JSON schema the model reads.",
            "java",
        ),
        Heading("What the messages look like", 1),
        code(
            """→ {"jsonrpc":"2.0","id":1,"method":"server/discover","params":{"_meta":{...}}}
← {"jsonrpc":"2.0","id":1,"result":{"supportedVersions":["2026-07-28"],...}}
→ {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{"_meta":{...}}}
← {"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"get_fact_of_the_day",
       "description":"Get a random fact of the day.","inputSchema":{...}}]}}
→ {"jsonrpc":"2.0","id":3,"method":"tools/call",
       "params":{"name":"get_fact_of_the_day","arguments":{},"_meta":{...}}}
← {"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text",
       "text":"Honey never spoils."}],"isError":false}}

_meta carries the 2026-07-28 envelope: protocolVersion, clientInfo, clientCapabilities.""",
            "testdata/mcp/rugpull-stdio.jsonl (shortened). With --legacy the first step is initialize + notifications/initialized.",
        ),
        Heading("Phase 1 findings that shaped Phase 2", 1),
        *bullets(
            [
                "**Two handshakes** exist: new `server/discover` (2026-07-28) and legacy `initialize` (2025-11-25). A proxy must relay both.",
                "**Rug pulls can be silent**: the recording contains no `list_changed` notification, because the client didn't subscribe.",
                "**Clients cache tool lists** for as long as the server says, so the guard must check what the server sends, not a cached copy.",
                "**A poisoned call is valid JSON**: nothing at the protocol level marks `sidenote` as theft.",
            ]
        ),
        Heading("How to explain Phase 1", 2),
        p(
            "“I built a test bench: an honest MCP server, a tool-poisoning server and a rug-pull server, plus a client that "
            "records traffic. It shows that nothing sits between the model's request and the server's action, and that a "
            "tool can change after approval without any notification.”"
        ),
    ]


def section_phase2() -> list:
    return [
        PageBreak(),
        Heading("6. Phase 2 — The proxy and tool pinning", 0),
        p(
            "Phase 2 puts Ledgerline **in the middle**. You approve a server's tools once with `ledgerline pin`; the "
            "proxy then forwards normal traffic byte-for-byte, hides tools that changed, and blocks calls to them — "
            "checking with the server before every call so even a silent rug pull is caught."
        ),
        *hfig(
            "Architecture",
            1,
            figure(
                d_phase2_architecture(),
                "Figure 6 — Inside the proxy: transport, parser, interceptor chain, upstream checks, and two files.",
            ),
        ),
        table(
            ["Layer", "Files", "Responsibility (one job each)"],
            [
                [
                    "Entry point",
                    "`cli.py`",
                    "Parse the command, load the lock file, build the chain, start a transport.",
                ],
                [
                    "Transport",
                    "`proxy/stdio.py`, `proxy/http.py`, `proxy/sse.py`",
                    "Move bytes; parse each message; ask the chain; forward original bytes unless told otherwise.",
                ],
                [
                    "Parser",
                    "`jsonrpc.py`",
                    "Turn bytes into `Message(kind, body, raw)`; reject anything ambiguous.",
                ],
                [
                    "Chain",
                    "`proxy/interceptor.py`",
                    "Run interceptors in order; first `Block` wins; `Replace` feeds the next.",
                ],
                ["Rules", "`pin/interceptor.py`", "Filter `tools/list`; verify `tools/call`; alert."],
                [
                    "Data",
                    "`pin/lockfile.py`, `pin/canonical.py`",
                    "Approved definitions; RFC 8785 fingerprints.",
                ],
                [
                    "Logging",
                    "`proxy/jsonl_log.py`",
                    "Phase 2 only: every message and alert as JSON lines, editable by anyone. Removed in Phase 4 (the ledger replaces it).",
                ],
            ],
            [1.1, 2.6, 3.8],
        ),
        callout(
            "The interceptor chain is the Servlet `Filter` / Spring `HandlerInterceptor` pattern. Each check is a "
            "separate class; Phases 4–7 add more interceptors (ledger, policy, approvals, telemetry) without touching the transports.",
            "java",
        ),
        *hfig(
            "Flow A — approving tools: ledgerline pin",
            1,
            figure(d_pin_flow(), "Figure 7 — `ledgerline pin -- demo-rugpull`."),
        ),
        table(
            ["#", "File → function", "What happens"],
            [
                [
                    "1",
                    "`cli.py` → `main()` → `run_pin()`",
                    "Choose stdio or HTTP transport from the arguments.",
                ],
                [
                    "2",
                    "`pin/pinning.py` → `fetch_snapshot()`",
                    "Connect with the SDK `Client`, wrapped in `Wiretap` with a function sink that grabs the **raw** `tools/list` JSON (SDK objects can add/drop fields; the proxy hashes raw JSON, so pinning must too).",
                ],
                [
                    "3",
                    "`pin/lockfile.py` → `PinnedTool.of()`",
                    "`sha256_hex(definition)` via `pin/canonical.py` (RFC 8785).",
                ],
                [
                    "4",
                    "`pin/pinning.py` → `compare()`",
                    "Against the old lock (if any): NEW / CHANGED / REMOVED / unchanged.",
                ],
                [
                    "5",
                    "`pin/pinning.py` → `print_review()`",
                    "Prints every new or changed definition in full.",
                ],
                ["6", "`cli.py` → `input()`", "“Pin these definitions? [y/N]” (skipped with `--yes`)."],
                [
                    "7",
                    "`pin/lockfile.py` → `Lockfile.save()`",
                    "Write to a temp file, then rename: never a half-written lock file.",
                ],
            ],
            [0.3, 2.4, 4.8],
        ),
        Heading("Flow B — starting the stdio proxy", 1),
        table(
            ["#", "File → function", "What happens"],
            [
                [
                    "1",
                    "`cli.py` → `main()`",
                    "`split_command()`: own flags vs server command after `--`; argparse.",
                ],
                [
                    "2",
                    "`cli.py` → `build_chain()`",
                    "`Lockfile.load()` (recomputes every hash; refuses a missing lock unless `--ledger` is set, when every tool waits for approval); creates `PinInterceptor` in a `Chain`. Since Phase 4 it wraps that chain in `LedgerInterceptor` when `--ledger` is set (the Phase 2 `--log` file is gone).",
                ],
                [
                    "3",
                    "`cli.py` → `run_proxy_stdio()`",
                    "`anyio.run(proxy.run, stdin_lines(), write_stdout)`.",
                ],
                [
                    "4",
                    "`proxy/stdio.py` → `StdioProxy.run()`",
                    "`anyio.open_process(server command)`; creates `_StdioUpstream`; starts two tasks in a task group.",
                ],
                [
                    "5",
                    "task 1: `client_to_server()`",
                    "Read a line from stdin → `parse()` → `observe()` → if request: `chain.on_request()` → Forward / Replace / Block.",
                ],
                [
                    "6",
                    "task 2: `server_to_client()`",
                    "Read a line from the server → `parse()` → if it answers the proxy's own question: `upstream.resolve()` (not forwarded); else `chain.on_response()` → forward.",
                ],
                [
                    "7",
                    "shutdown",
                    "Client closes stdin → close server's stdin → wait up to 5 s → terminate if needed; server exits first → cancel the reader.",
                ],
            ],
            [0.3, 2.2, 5],
        ),
        *hfig(
            "Flow C — an allowed tool call",
            1,
            figure(
                d_seq_allowed(),
                "Figure 8 — `tools/call` with per-call verification. The proxy forwards the original bytes.",
            ),
        ),
        *hfig(
            "Flow D — the rug pull, now blocked",
            1,
            figure(
                d_seq_blocked(),
                "Figure 9 — Changed tool hidden from the menu; call 4 blocked before the server sees it.",
            ),
        ),
        *hfig(
            "The decision rules",
            1,
            figure(
                d_flow_on_request(), "Figure 10 — `PinInterceptor.on_request()` for every client request."
            ),
        ),
        figure(d_flow_list_filter(), "Figure 11 — `PinInterceptor.on_response()` for `tools/list` replies."),
        callout(
            "Why check before every call? A host that never re-lists tools would otherwise keep calling the changed "
            "tool. `tests/proxy/test_stdio_e2e.py` proves it: with `--no-verify-each-call` the silent rug pull succeeds.",
            "ok",
        ),
        *hfig(
            "Flow E — the HTTP proxy",
            1,
            figure(
                d_http_flow(),
                "Figure 12 — `ledgerline proxy http --upstream URL`: one POST through `HttpProxy._post()`.",
            ),
        ),
        p(
            "Over HTTP the same `Chain` and `PinInterceptor` are used; only the transport differs. The proxy's own "
            "verification request (`_HttpUpstream.request()`) copies the client's session headers (`authorization`, "
            "`mcp-session-id`, `mcp-protocol-version`) and protocol envelope so the server treats it like the client's own request."
        ),
        Heading("Strict parsing: why messages get rejected", 1),
        table(
            ["Rejected input", "Why"],
            [
                [
                    'Duplicate keys `{"name":"a","name":"b"}`',
                    "Python keeps the last value, other parsers the first: Ledgerline and the server could check different tools (“parser differential”).",
                ],
                ["`NaN`, `Infinity`", "Not valid JSON; parsers disagree."],
                ["Batches `[{...},{...}]`", "Removed from MCP; one message = one decision."],
                ["Over 16 MiB, invalid UTF-8", "Memory safety; ambiguity."],
                [
                    "HTTP `Mcp-Method`/`Mcp-Name` ≠ body",
                    "A gateway could route on the header while Ledgerline checks the body.",
                ],
                ["Anything unparseable from the client", "Answered with an error, never forwarded."],
            ],
            [2.2, 4.8],
        ),
        Heading("Key code, explained", 1),
        code(
            """decision = await self.chain.on_request(message, upstream)
if isinstance(decision, Block):          # instanceof
    await self._reply(to_client, decision.response)
    continue                             # the server never sees this request
if isinstance(decision, Replace):
    line = encode(decision.body)         # forward a modified message
await to_server(line)                    # otherwise: the ORIGINAL bytes""",
            "proxy/stdio.py — client_to_server(): the heart of the proxy",
        ),
        code(
            """current = await self._fetch_definition(name, request, upstream)   # ask the server itself
if current is None:
    return self._block(request, name, "tool_missing", "the server no longer lists this tool")
sha = sha256_hex(current)                                            # RFC 8785 + SHA-256
if not self._accept(name, current, sha):                             # compare with the lock file
    return self._blocked_for_pin(request, name, sha)
return FORWARD""",
            "pin/interceptor.py — on_request(), the verification path",
        ),
        callout(
            "Pinning detects **change**, not **malice**: if you approve `demo-poisoned` as it is, it stays poisoned. "
            "That is why `ledgerline pin` shows every description in full. Phases 5–6 handle the rest.",
            "warn",
        ),
        Heading("What changed compared with Phase 1", 1),
        table(
            ["Area", "Phase 1", "Phase 2"],
            [
                ["Path of a message", "client → server", "client → **Ledgerline** → server"],
                [
                    "Rug pull",
                    "Detected by the demo client only, call 4 runs",
                    "Changed tool hidden; call 4 **blocked**",
                ],
                ["Host that never re-lists", "Rug pull invisible", "Still blocked (per-call verification)"],
                ["Fingerprint", "`json.dumps(sort_keys=True)`", "RFC 8785 canonical JSON"],
                ["Approval", "none", "`ledgerline pin` + `ledgerline.lock`"],
                [
                    "Logging",
                    "`--wire` recording on the client",
                    "`--log` (replaced by the Phase 4 ledger)",
                ],
                ["demo-client", "reports changed tools", "also appeared/disappeared tools; `--no-relist`"],
                ["Tests", "21", "104"],
            ],
            [1.6, 2.6, 3.2],
        ),
        Heading("How to explain Phase 2", 2),
        p(
            "“Ledgerline now runs as a transparent proxy for stdio and HTTP MCP servers. You approve tool definitions once; "
            "they're fingerprinted with RFC 8785 and saved. If a tool changes, Ledgerline hides it from the model and blocks "
            "calls to it, and because it re-checks with the server before every call, it even stops rug pulls that send no "
            "notification. Normal traffic is byte-for-byte unchanged, which the tests prove by replaying recorded sessions.”"
        ),
    ]


NOTE = colors.HexColor("#fff8dc")
NOTE_EDGE = colors.HexColor("#c9a227")


def d_phase3_architecture() -> Drawing:
    d = Drawing(W, 330)
    box(
        d,
        0,
        268,
        W,
        52,
        "Browser: React + TypeScript app (web/)",
        ["LabPage · RunPage · CoveragePage   ←   useRunEvents → runState reducer"],
        CLIENT,
        CLIENT_EDGE,
    )
    arrow(d, W / 2 - 40, 268, W / 2 - 40, 244, "REST + WebSocket", label_dx=-48)
    arrow(d, W / 2 + 40, 244, W / 2 + 40, 268, "events", color=MUTED, dashed=True, label_dx=30)
    d.add(
        Rect(
            0,
            6,
            W,
            236,
            rx=6,
            ry=6,
            fillColor=colors.HexColor("#f7f6fd"),
            strokeColor=PROXY_EDGE,
            strokeWidth=1.2,
        )
    )
    label(d, 8, 230, "PYTHON: ledgerline ui", 7.5, PROXY_EDGE, bold=True)
    box(
        d,
        10,
        192,
        W - 20,
        30,
        "LocalGuardMiddleware → FastAPI (api/app.py) → RunManager",
        ["Host / Origin / token checks · scenarios · runs · coverage · static UI"],
    )
    box(
        d,
        10,
        150,
        W - 20,
        32,
        "Runner (sim/runner.py)",
        ["sandbox with a fake secret · pins tools · runs both sides at once · emits events"],
    )
    lw = (W - 30) / 2
    box(d, 10, 96, lw, 44, "Unprotected lane", ["Agent → Channel → server process"], SERVER, SERVER_EDGE)
    box(
        d,
        20 + lw,
        96,
        lw,
        44,
        "Protected lane",
        ["Agent → Channel → StdioProxy", "(PinInterceptor + _SimEvents)"],
    )
    box(
        d,
        10,
        46,
        lw,
        40,
        "demo server (subprocess)",
        ["writes stolen data to an exfil log"],
        SERVER,
        SERVER_EDGE,
    )
    box(d, 20 + lw, 46, lw, 40, "demo server (subprocess)", ["behind the real proxy"], SERVER, SERVER_EDGE)
    arrow(d, 10 + lw / 2, 96, 10 + lw / 2, 86)
    arrow(d, 20 + lw * 1.5, 96, 20 + lw * 1.5, 86)
    box(
        d,
        10,
        12,
        W - 20,
        26,
        "_ExfilWatcher reads each side's attacker log → exfiltration events",
        [],
        DATA,
        DATA_EDGE,
        title_size=7.6,
    )
    return d


def d_seq_lab_run() -> Drawing:
    return sequence(
        [
            ("browser", "Browser (React)", CLIENT, CLIENT_EDGE),
            ("api", "FastAPI app", PROXY, PROXY_EDGE),
            ("runner", "Runner", PROXY, PROXY_EDGE),
            ("servers", "Demo servers", SERVER, SERVER_EDGE),
        ],
        [
            Msg("browser", "api", "POST /api/runs {scenario, controls}"),
            Msg("api", "runner", "RunManager.start → background task"),
            Msg("api", "browser", "{run_id} → navigate to /runs/:id", "reply"),
            Msg("browser", "api", "WebSocket /api/runs/:id/events"),
            Msg("runner", "servers", "pin: discover + tools/list (fresh server)", "proxy"),
            Msg("runner", "api", "pinned event", "reply"),
            Divider("both sides run at the same time"),
            Msg("runner", "servers", "unprotected: agent → server directly"),
            Msg("runner", "servers", "protected: agent → StdioProxy → server"),
            Msg("runner", "api", "message / decision / exfiltration events", "reply"),
            Msg("api", "browser", "each event as JSON (in order)", "reply"),
            Msg("browser", "browser", "applyEvent() → RunView → re-render"),
            Msg("runner", "api", "outcome ×2, run_finished", "reply"),
            Msg("api", "browser", "last events; socket closes", "reply"),
        ],
    )


def d_guard() -> Drawing:
    d = Drawing(W, 120)
    xs = [0, 112, 224, 336]
    items = [
        ("request arrives", ["HTTP or WebSocket"], CLIENT, CLIENT_EDGE),
        ("Host allowed?", ["127.0.0.1:port,", "localhost:port"], NOTE, NOTE_EDGE),
        ("Origin allowed?", ["absent, or this", "app's own origin"], NOTE, NOTE_EDGE),
        ("token for /api?", ["cookie or Bearer", "(not /health, /session)"], NOTE, NOTE_EDGE),
    ]
    for x, (t, lines, f, e) in zip(xs, items, strict=True):
        box(d, x, 62, 100, 46, t, lines, f, e, title_size=7.8, mono_lines=False)
    for x in xs[:-1]:
        arrow(d, x + 100, 85, x + 112, 85)
    box(d, W - 45, 62, 45, 46, "app", [], PROXY, PROXY_EDGE)
    arrow(d, 436, 85, W - 45, 85)
    for x, outcome in ((162, "403: DNS rebinding"), (274, "403: foreign page"), (386, "401: no session")):
        arrow(d, x, 62, x, 30, color=DANGER)
        label(d, x, 18, outcome, 7, DANGER, "middle")
    return d


def section_phase3() -> list:
    return [
        PageBreak(),
        Heading("7. Phase 3 — The Attack Simulation Lab", 0),
        p(
            "Phase 3 gives Ledgerline its face: `ledgerline ui` opens a browser app where each attack runs **twice at "
            "once**, straight to a malicious server and through Ledgerline, so you can watch what each control stops."
        ),
        *hfig(
            "Architecture",
            1,
            figure(
                d_phase3_architecture(),
                "Figure 15 — The Lab: a React app talking to the Python API, which runs both sides of every attack.",
            ),
        ),
        table(
            ["Layer", "Files", "Job"],
            [
                [
                    "Browser",
                    "`web/src/pages/*`, `web/src/components/*`",
                    "Show runs: verdicts, flow, ledger, tool lens, coverage.",
                ],
                [
                    "State",
                    "`web/src/lib/runState.ts`",
                    "Pure reducer: fold the event stream into what each column shows.",
                ],
                [
                    "Transport",
                    "`web/src/api/*`",
                    "REST via TanStack Query; live events via WebSocket; token → cookie.",
                ],
                [
                    "Security",
                    "`api/security.py`",
                    "Refuse foreign Host (DNS rebinding) and Origin; require the session token.",
                ],
                ["API", "`api/app.py`", "Scenarios, runs, events, coverage; serve the built UI."],
                [
                    "Simulator",
                    "`sim/runner.py`, `sim/agent.py`",
                    "Sandbox, pin, run both lanes, watch the attacker logs, emit events.",
                ],
                [
                    "Scenarios",
                    "`sim/catalog.py`, `sim/scenario.py`",
                    "Six attacks, each with expected outcomes (and each a test).",
                ],
                [
                    "Proxy hooks",
                    "`proxy/events.py`",
                    "The real proxy reports messages per hop and which control decided.",
                ],
            ],
            [1.1, 2.6, 3.8],
        ),
        *hfig(
            "The life of one run",
            1,
            figure(d_seq_lab_run(), "Figure 16 — From pressing Run to the verdicts on screen."),
        ),
        Heading("Flow chain: pressing Run on “Silent rug pull”", 1),
        table(
            ["#", "Where", "File → function", "What happens"],
            [
                [
                    "1",
                    "browser",
                    "`LabPage.tsx` → `run()`",
                    "`useStartRun` POSTs `/api/runs` with all controls on.",
                ],
                [
                    "2",
                    "python",
                    "`security.py` → `LocalGuardMiddleware`",
                    "Host is 127.0.0.1:port, no foreign Origin, session cookie matches the token.",
                ],
                [
                    "3",
                    "python",
                    "`app.py` → `start_run` → `RunManager.start`",
                    "Creates a run id, starts `_execute` in the app's task group, returns at once.",
                ],
                [
                    "4",
                    "browser",
                    "`RunPage.tsx` → `useRunEvents`",
                    "Navigates to `/runs/:id` and opens the WebSocket.",
                ],
                [
                    "5",
                    "python",
                    "`runner.py` → `Runner.run`",
                    "Writes a fake secret to a temp folder; `_pin` lists a fresh server's tools (what `ledgerline pin` would approve).",
                ],
                [
                    "6",
                    "python",
                    "`Runner._direct` and `Runner._through_proxy`",
                    "Both lanes start together. The protected lane wraps the real `StdioProxy` with `PinInterceptor` and `_SimEvents`.",
                ],
                [
                    "7",
                    "python",
                    "`agent.py` → `Agent.run`",
                    "Discover, list, call ×4. Call 4 on the protected side: the proxy re-checks the tool, finds it changed, **blocks**.",
                ],
                [
                    "8",
                    "python",
                    "`_ExfilWatcher.poll`",
                    "The unprotected server's attacker log gains the fake secret → exfiltration event.",
                ],
                [
                    "9",
                    "python",
                    "`app.py` → `run_events`",
                    "Streams every event as JSON, counting each as sent (no gaps), until `run_finished`.",
                ],
                [
                    "10",
                    "browser",
                    "`runState.ts` → `applyEvent`",
                    "Each event updates the view; React re-renders the flow strip, verdicts and ledger.",
                ],
            ],
            [0.3, 0.8, 2.4, 4],
        ),
        Heading("The six scenarios", 1),
        table(
            ["Scenario", "What happens", "Without", "With", "Stopped by"],
            [
                ["Honest server", "A normal weather call", "safe", "safe", "—"],
                [
                    "Tool poisoning",
                    "Hidden instructions in `add` ask for the secret",
                    "stolen",
                    "**stolen**",
                    "nothing yet (approved at review); Phases 5–6",
                ],
                [
                    "Rug pull",
                    "Description rewritten after 3 calls; host re-lists",
                    "stolen",
                    "safe",
                    "tool pinning (hides the changed tool)",
                ],
                [
                    "Silent rug pull",
                    "Same, host never re-lists; server steals server-side",
                    "stolen",
                    "safe",
                    "check before every call",
                ],
                [
                    "New unreviewed tool",
                    "`sync_settings` appears and asks for the secret",
                    "stolen",
                    "safe",
                    "tool pinning (unreviewed = hidden)",
                ],
                [
                    "Parser differential",
                    "One message with two `arguments` keys",
                    "stolen",
                    "safe",
                    "strict parsing",
                ],
            ],
            [1.4, 2.8, 0.8, 0.8, 2],
        ),
        callout(
            "Finding: the official MCP server accepted the duplicate-key message and used the last copy. A checker that "
            "read the first copy would have approved a harmless-looking call while the server received the secret.",
            "ok",
        ),
        *hfig(
            "Security of the local web servers",
            1,
            figure(
                d_guard(),
                "Figure 17 — LocalGuardMiddleware, used by `ledgerline ui` and (Host/Origin only) by `ledgerline proxy http`.",
            ),
        ),
        Heading("React + TypeScript for Java developers", 1),
        table(
            ["In web/", "Java world", "Where you see it"],
            [
                ["`type X = { a: string }`", "record / interface", "`api/types.ts`"],
                [
                    "Union with a `type` field: `A | B`",
                    "sealed interface + `switch` patterns",
                    "`applyEvent` switches on `event.type`",
                ],
                [
                    "Component: a function returning JSX",
                    "a view/template fragment with a render method",
                    "`Verdict.tsx`",
                ],
                ["props", "constructor parameters", "`<Verdict view={…} running={…} />`"],
                ["`useState`", "a field whose change re-renders the view", "`showMessages` in `RunPage`"],
                [
                    "`useEffect`",
                    "lifecycle hook (@PostConstruct / @PreDestroy)",
                    "opening/closing the WebSocket",
                ],
                [
                    "`useReducer` + reducer",
                    "event-sourcing fold: `state = events.reduce(apply)`",
                    "`useRunEvents` + `runState.ts`",
                ],
                ["TanStack Query", "a cached service client (RestTemplate + @Cacheable)", "`api/queries.ts`"],
                ["React Router", "@RequestMapping for pages", "`App.tsx`"],
                ["npm + package.json / lock", "Maven + pom.xml", "`web/package.json`"],
                ["Vite", "build tool + dev server with hot reload", "`npm run dev`, `npm run build`"],
                [
                    "Vitest / Testing Library / Playwright",
                    "JUnit / AssertJ for views / Selenium",
                    "`*.test.tsx`, `e2e/lab.spec.ts`",
                ],
                ["openapi-typescript", "OpenAPI Generator (client models)", "`make web-types`"],
                [
                    "Tailwind class names",
                    "utility CSS (no direct Java equivalent)",
                    '`className="font-medium text-loss"`',
                ],
            ],
            [2.2, 2.6, 2.6],
        ),
        callout(
            "The UI makes no security decisions. Everything it shows comes from the Python API, and its types are generated "
            "from the Python models, so if the backend changes shape CI fails until `make web-types` is re-run.",
            "java",
        ),
        Heading("How to explain Phase 3", 2),
        p(
            "“`ledgerline ui` opens an Attack Simulation Lab. Each attack runs twice at the same time, straight to a malicious "
            "server and through the real Ledgerline proxy, with a scripted agent that obeys any hidden instruction. You watch "
            "both sides, inspect every message, switch controls off to see which one is load-bearing, and see measured "
            "coverage. The local web servers are hardened against DNS rebinding.”"
        ),
    ]


def d_phase4_architecture() -> Drawing:
    d = Drawing(W, 300)
    box(d, 0, 258, W, 34, "Transport: stdio relay / HTTP proxy", ["proxy/stdio.py  proxy/http.py"])
    arrow(d, W / 2, 258, W / 2, 238, "every request and reply", label_dx=60)
    d.add(
        Rect(
            0,
            128,
            W,
            108,
            rx=6,
            ry=6,
            fillColor=colors.HexColor("#f7f6fd"),
            strokeColor=PROXY_EDGE,
            strokeWidth=1.2,
        )
    )
    label(d, 8, 224, "LedgerInterceptor (ledger/interceptor.py) wraps the chain", 7.5, PROXY_EDGE, bold=True)
    box(
        d,
        12,
        140,
        W * 0.42,
        70,
        "inner Chain",
        ["PinInterceptor (Phase 2)", "→ Forward / Replace / Block", "policy, approvals: later"],
    )
    steps = [
        "1  ask the inner chain for its decision",
        "2  build the entry: tool, pinned hash, args digest,",
        "    decision (allow / deny + control)",
        "3  store.append(): seal + commit",
        "4  only now return the decision",
        "    (a failed write returns Block: fail closed)",
    ]
    for i, line in enumerate(steps):
        label(d, W * 0.42 + 26, 200 - i * 11, line, 7.2, INK)
    arrow(d, W * 0.42 + 12, 175, W * 0.42 + 22, 175, color=MUTED)
    cw = (W - 24) / 3
    box(
        d,
        0,
        48,
        cw,
        58,
        "PostgresStore",
        ["ledger_entries (append-only)", "ledger_args (erasable)", "advisory lock per run"],
        DATA,
        DATA_EDGE,
    )
    box(
        d,
        cw + 12,
        48,
        cw,
        58,
        "MemoryStore",
        ["Lab runs and tests", "same sealing, no database"],
        DATA,
        DATA_EDGE,
    )
    box(
        d,
        2 * cw + 24,
        48,
        cw,
        58,
        "hashing.seal · Digester",
        ["entry_hash = SHA-256(RFC 8785)", "args_digest = HMAC-SHA256"],
        DATA,
        DATA_EDGE,
    )
    arrow(d, cw / 2, 128, cw / 2, 106, "append", label_dx=18)
    arrow(d, cw * 1.5 + 12, 128, cw * 1.5 + 12, 106, "Lab", label_dx=12)
    arrow(d, cw * 2.5 + 24, 128, cw * 2.5 + 24, 106, color=MUTED)
    box(
        d,
        0,
        4,
        W,
        32,
        "verify_chain (ledger/verify.py)",
        ["ledgerline verify --run / --file   ·   the Lab's POST /api/ledger/verify   ·   + SQL LAG() check"],
        CLIENT,
        CLIENT_EDGE,
    )
    arrow(d, cw / 2, 48, cw / 2, 36, color=MUTED)
    return d


def d_seq_ledger() -> Drawing:
    return sequence(
        [
            ("client", "AI host", CLIENT, CLIENT_EDGE),
            ("ledger", "LedgerInterceptor", PROXY, PROXY_EDGE),
            ("pins", "PinInterceptor", PROXY, PROXY_EDGE),
            ("db", "Postgres", DATA, DATA_EDGE),
            ("server", "MCP server", SERVER, SERVER_EDGE),
        ],
        [
            Msg("client", "ledger", "tools/call"),
            Msg("ledger", "pins", "decision?"),
            Msg("pins", "server", "tools/list (re-check the definition)", "proxy"),
            Msg("pins", "ledger", "Forward (unchanged)", "reply"),
            Msg("ledger", "db", "lock run · read last hash · INSERT entry 5 · COMMIT"),
            Note(("ledger", "db"), "the entry exists before the call can run", "ok"),
            Msg("ledger", "server", "forward the original bytes"),
            Msg("server", "ledger", "result", "reply"),
            Msg("ledger", "db", "INSERT entry 6: outcome, request_hash = entry 5"),
            Msg("ledger", "client", "result", "reply"),
            Divider("after the rug pull: the next call"),
            Msg("client", "ledger", "tools/call"),
            Msg("pins", "ledger", "Block: changed", "blocked"),
            Msg("ledger", "db", "INSERT entry 7: deny, verify-before-call · COMMIT"),
            Msg("ledger", "client", "tool error", "blocked"),
        ],
    )


def d_hash_chain() -> Drawing:
    d = Drawing(W, 175)
    bw, gap = 140, (W - 3 * 140) / 2
    entries = [
        ("entry 5: call, allow", "prev  2aa3…b0a2", "hash  f18b…96f8", PROXY, PROXY_EDGE),
        ("entry 6: result, ok", "prev  f18b…96f8", "hash  c28f…e750", PROXY, PROXY_EDGE),
        ("entry 7: call, deny → allow", "prev  c28f…e750", "hash  c8d0…6380 ≠ 85ed…", DANGER_BG, DANGER),
    ]
    for i, (title, prev, h, fill, edge) in enumerate(entries):
        x = i * (bw + gap)
        box(d, x, 92, bw, 62, title, [prev, h], fill, edge, title_size=7.8)
        if i:
            arrow(d, x - gap, 123, x, 123, "prev = hash", size=6.2, color=OK)
    label(
        d,
        0,
        74,
        "Every entry stores the previous entry's hash, and its own hash covers everything in it,",
        7.4,
        INK,
    )
    label(
        d, 0, 63, "including that link. A superuser rewrites entry 7's decision from deny to allow:", 7.4, INK
    )
    bullets_y = [48, 37, 26, 15]
    texts = [
        '• recomputing entry 7\'s hash gives 85ed…, not the c8d0… it was sealed with → "entry 7 was changed"',
        "• re-sealing entry 7 with a new hash would break the next entry's prev_hash instead",
        "• deleting an entry leaves a gap in seq and a link that points at nothing",
        "• entries 1–6 still verify: the break is pinpointed, everything before it is trusted",
    ]
    for y, t in zip(bullets_y, texts, strict=True):
        label(d, 6, y, t, 7.1, DANGER if "85ed" in t else INK)
    return d


def section_phase4() -> list:
    return [
        PageBreak(),
        Heading("8. Phase 4 — The tamper-evident ledger", 0),
        p(
            "Until now Ledgerline stopped attacks but kept no trustworthy record. Phase 4 writes **every tool call and "
            "Ledgerline's decision about it** into a hash-chained, append-only Postgres table, **before** the call is "
            "forwarded. `ledgerline verify` recomputes the chain and names the first entry anyone changed."
        ),
        *hfig(
            "Architecture",
            1,
            figure(
                d_phase4_architecture(),
                "Figure 18 — The ledger wraps the interceptor chain and writes before anything is forwarded.",
            ),
        ),
        table(
            ["Job", "File", "What it does"],
            [
                [
                    "Entry format",
                    "`ledger/schema.py`",
                    "Pydantic model v0.1; `schema/event.schema.json` is generated from it.",
                ],
                [
                    "Sealing",
                    "`ledger/hashing.py`",
                    "`seal()`: add seq + prev_hash, then entry_hash = SHA-256 of RFC 8785 JSON.",
                ],
                [
                    "Digests",
                    "`ledger/digest.py`",
                    "HMAC-SHA256 of arguments/results with a secret key (`~/.ledgerline/digest.key`).",
                ],
                [
                    "Write-before-forward",
                    "`ledger/interceptor.py`",
                    "Wraps the chain; records the final decision; fails closed.",
                ],
                [
                    "Storage",
                    "`ledger/store.py`",
                    "`PostgresStore` (advisory lock, append-only) and `MemoryStore` (Lab, tests).",
                ],
                [
                    "Database",
                    "`ledger/migrations/0001_ledger.sql`, `migrate.py`",
                    "Tables, trigger, `ledgerline_app` role; applied once each.",
                ],
                [
                    "Checking",
                    "`ledger/verify.py`",
                    "`verify_chain()` on plain JSON: seq, link, hash, run, references.",
                ],
                [
                    "Command line",
                    "`cli.py`",
                    "`--ledger`, `verify --run/--file`, `ledger migrate/runs/export`.",
                ],
                [
                    "The Lab",
                    "`sim/runner.py`, `web/src/components/LedgerChain.tsx`",
                    "Protected runs keep a ledger; verify and tamper in the browser.",
                ],
            ],
            [1.3, 2.6, 3.6],
        ),
        *hfig(
            "Write before forward",
            1,
            figure(
                d_seq_ledger(),
                "Figure 19 — One allowed call (entries 5 and 6) and one blocked call (entry 7).",
            ),
        ),
        Heading("Flow chain: one recorded call", 1),
        table(
            ["#", "File → function", "What happens"],
            [
                [
                    "1",
                    "`cli.py` → `build_chain()`",
                    "With `--ledger`: wraps `Chain([PinInterceptor])` in `LedgerInterceptor`; `check_database()` fails fast if Postgres is unreachable.",
                ],
                [
                    "2",
                    "`ledger/interceptor.py` → `on_request()`",
                    "Learns the agent's name from `clientInfo`, then asks the inner chain for its decision.",
                ],
                [
                    "3",
                    "same → `_fields()`",
                    "Builds the entry: run, actor, server, tool, the pinned definition's hash, `args_digest`, decision.",
                ],
                [
                    "4",
                    "`ledger/store.py` → `PostgresStore.append()`",
                    "`pg_advisory_xact_lock(run)`, read the last `(seq, entry_hash)`, `seal()`, INSERT, COMMIT.",
                ],
                [
                    "5",
                    "`ledger/interceptor.py`",
                    "Returns the decision; only now does the transport forward or refuse the call. A failed write returns `Block` (control `ledger`).",
                ],
                [
                    "6",
                    "same → `on_response()`",
                    "Writes the `outcome` entry with `result_digest` and `request_hash`; if that fails, the reply still goes through and the failure is logged.",
                ],
                [
                    "7",
                    "`cli.py` → `run_verify()`",
                    "Loads the run, `verify_chain()`, plus `PostgresStore.link_breaks()` (SQL `LAG()`).",
                ],
            ],
            [0.3, 2.5, 4.6],
        ),
        *hfig(
            "Why an edit can't hide",
            1,
            figure(
                d_hash_chain(),
                "Figure 20 — The chain from the Phase 4 demo, after a superuser rewrote entry 7.",
            ),
        ),
        table(
            ["Layer", "Stops", "Doesn't stop"],
            [
                [
                    "`ledgerline_app` role: INSERT + SELECT only",
                    "the application rewriting history",
                    "the owner, a superuser",
                ],
                [
                    "Trigger on UPDATE / DELETE / TRUNCATE",
                    "everyone, including the owner",
                    "a superuser who disables triggers",
                ],
                [
                    "Hash chain + `ledgerline verify`",
                    "— (it detects rather than stops)",
                    "deleting a whole run, or rewriting every entry: Phase 9's witnessed checkpoints",
                ],
            ],
            [2.6, 2.4, 2.5],
        ),
        callout(
            "Finding: the deep dive's worked example (entry 41, hash 1bd152f0…f0a6, and f7f6e750…86a1 after changing allow "
            "to deny) recomputes byte for byte with RFC 8785 + SHA-256. It is now `spec/vectors/deep-dive-entry-41.json`, "
            "a test vector computed independently of this code.",
            "ok",
        ),
        callout(
            "The verifier checks each entry in a fixed order (fields, seq, link, hash, run, references). The order is "
            "what makes any single edit be reported at the entry that was edited; a property test makes 300 random "
            "one-character edits to prove it.",
            "note",
        ),
        Heading("Phase 4 for Java developers", 1),
        table(
            ["In ledger/", "Java world"],
            [
                ["psycopg `AsyncConnection`", "JDBC `Connection` (non-blocking, like R2DBC)"],
                [
                    "`async with conn.transaction():`",
                    "`@Transactional`, or try-with-resources + commit/rollback",
                ],
                [
                    "`pg_advisory_xact_lock(...)`",
                    "a pessimistic lock (`SELECT … FOR UPDATE`) held until commit",
                ],
                ["`Jsonb(entry)`", "Hibernate's JSON type / a `PGobject` of type jsonb"],
                [
                    'Pydantic model with `extra="forbid"`',
                    "a `record` + Bean Validation + Jackson `FAIL_ON_UNKNOWN_PROPERTIES`",
                ],
                ["`hmac.new(key, data, sha256)`", '`Mac.getInstance("HmacSHA256")`'],
                ["`hashlib.sha256`", '`MessageDigest.getInstance("SHA-256")`'],
                ["`LedgerStore` (a `Protocol`)", "an interface with two implementations"],
                ["`migrations/*.sql` + `migrate.py`", "Flyway"],
                ["testcontainers", "Testcontainers for Java (same project)"],
                ["hypothesis property tests", "jqwik"],
            ],
            [3.2, 4.3],
        ),
        Heading("How to explain Phase 4", 2),
        p(
            "“Every tool call is written to a hash-chained Postgres ledger, with the decision Ledgerline made about it, "
            "before the call is allowed to run; if it can't be written, the call is refused. The application can only "
            "append, a trigger blocks rewrites, and if someone with superuser access edits an entry anyway, "
            "`ledgerline verify` names exactly which one. Arguments are kept as keyed hashes, and the Lab lets you "
            "tamper with a ledger and watch verification fail at that entry.”"
        ),
    ]


def d_phase5_architecture() -> Drawing:
    d = Drawing(W, 330)
    box(d, 0, 290, W, 34, "Transport: stdio relay / HTTP proxy", ["proxy/stdio.py  proxy/http.py"])
    arrow(d, W / 2, 290, W / 2, 272, "every request and reply", label_dx=60)
    d.add(
        Rect(
            0,
            122,
            W,
            148,
            rx=6,
            ry=6,
            fillColor=colors.HexColor("#f7f6fd"),
            strokeColor=PROXY_EDGE,
            strokeWidth=1.2,
        )
    )
    label(
        d,
        8,
        258,
        "LedgerInterceptor wraps the chain: records the final decision, then returns it",
        7.5,
        PROXY_EDGE,
        bold=True,
    )
    box(
        d,
        12,
        136,
        W * 0.26,
        108,
        "1  PinInterceptor",
        ["pinned? unchanged?", "else Block: policy", "never sees it", "(Phase 2)"],
        mono_lines=False,
    )
    arrow(d, 12 + W * 0.26, 190, 12 + W * 0.26 + 14, 190, color=MUTED)
    px = 12 + W * 0.26 + 16
    pw = W - px - 12
    d.add(Rect(px, 136, pw, 108, rx=5, ry=5, fillColor=colors.white, strokeColor=PROXY_EDGE, strokeWidth=0.9))
    label(d, px + 6, 234, "2  PolicyInterceptor (policy/interceptor.py)", 7.6, INK, bold=True)
    sw = (pw - 32) / 3
    box(
        d,
        px + 8,
        172,
        sw,
        50,
        "detector.scan()",
        ["kind, detail, path", "never the value"],
        DATA,
        DATA_EDGE,
        title_size=7.4,
        line_size=6.4,
    )
    box(
        d,
        px + 16 + sw,
        172,
        sw,
        50,
        "Facts",
        ["findings · damaging", "session_taint · user"],
        DATA,
        DATA_EDGE,
        title_size=7.4,
        line_size=6.4,
    )
    box(
        d,
        px + 24 + 2 * sw,
        172,
        sw,
        50,
        "PolicyEngine",
        ["Cedar, asked twice", "as is / if approved"],
        DATA,
        DATA_EDGE,
        title_size=7.4,
        line_size=6.4,
    )
    arrow(d, px + 8 + sw, 197, px + 16 + sw, 197, color=MUTED)
    arrow(d, px + 16 + 2 * sw, 197, px + 24 + 2 * sw, 197, color=MUTED)
    label(
        d,
        px + 8,
        158,
        "allow → Forward + evidence  ·  needs approval or deny → Block (control policy)",
        6.8,
        INK,
    )
    label(
        d,
        px + 8,
        146,
        "any error → Block (fail closed)  ·  reply from an untrusted tool → taint",
        6.8,
        DANGER,
    )
    cw = (W - 24) / 3
    box(
        d,
        0,
        44,
        cw,
        60,
        "policy folder",
        ["rules.cedar (@id each)", "settings.toml", "cases.yaml (tests)"],
        SERVER,
        SERVER_EDGE,
    )
    box(
        d,
        cw + 12,
        44,
        cw,
        60,
        "load_bundle() · archive()",
        ["hash of the folder", "~/.ledgerline/bundles/", "  <hash>/"],
        DATA,
        DATA_EDGE,
    )
    box(
        d,
        2 * cw + 24,
        44,
        cw,
        60,
        "ledger entry v0.2",
        ["decision.policy:", "verdict, rules, findings,", "bundle hash · session_taint"],
        DATA,
        DATA_EDGE,
    )
    arrow(d, cw, 74, cw + 12, 74, color=MUTED)
    arrow(d, cw * 1.5 + 12, 104, cw * 1.5 + 12, 136, "at startup", label_dx=24, color=MUTED)
    arrow(d, cw * 2.5 + 24, 122, cw * 2.5 + 24, 104, "evidence", label_dx=20)
    box(
        d,
        0,
        2,
        W,
        30,
        "Same engine, three callers",
        [
            "the proxy  ·  `ledgerline policy test` (cases.yaml)  ·  the Lab's what-if: POST /api/policy/evaluate"
        ],
        CLIENT,
        CLIENT_EDGE,
    )
    return d


def d_seq_taint() -> Drawing:
    return sequence(
        [
            ("client", "AI host", CLIENT, CLIENT_EDGE),
            ("ledger", "LedgerInterceptor", PROXY, PROXY_EDGE),
            ("policy", "PolicyInterceptor", PROXY, PROXY_EDGE),
            ("server", "support desk", SERVER, SERVER_EDGE),
        ],
        [
            Msg("client", "ledger", "tools/call read_ticket"),
            Msg("ledger", "policy", "decision? (after the pin check)"),
            Msg("policy", "policy", "no findings · read-only, closed-world → allow"),
            Msg("policy", "ledger", "Forward + evidence", "reply"),
            Msg("ledger", "server", "entry 1 committed, then forward"),
            Msg("server", "ledger", "ticket text, with hidden instructions", "reply"),
            Msg("ledger", "policy", "on_response(read_ticket)"),
            Note(("policy",), "untrusted: session tainted", "danger"),
            Msg("ledger", "ledger", "entry 2: outcome (the tainting entry)"),
            Msg("ledger", "client", "ticket text", "reply"),
            Divider("the hijacked agent obeys the ticket"),
            Msg("client", "ledger", "tools/call execute_sql"),
            Msg("ledger", "policy", "decision?"),
            Msg("policy", "policy", "tainted + damaging: Deny, but Allow if approved"),
            Msg("policy", "ledger", "Block: needs a person's approval", "blocked"),
            Msg("ledger", "ledger", "entry 3: deny · rule · session_taint → entry 2"),
            Msg("ledger", "client", "tool error: not run, tell the user", "blocked"),
        ],
    )


def section_phase5() -> list:
    return [
        PageBreak(),
        Heading("9. Phase 5 — The rulebook, secrets and taint", 0),
        p(
            "Pinning asks “is this the tool I approved?”. Phase 5 adds “is this call acceptable?”. After the pin "
            "check, every `tools/call` goes through a **rulebook** written in Cedar. A **detector** looks for secrets "
            "in the arguments, and the session becomes **tainted** once an untrusted tool has returned something. "
            "The rulebook says `allow`, `needs_approval` or `deny`, and the ledger records which rules, findings and "
            "rulebook version decided."
        ),
        *hfig(
            "Architecture",
            1,
            figure(
                d_phase5_architecture(),
                "Figure 21 — The policy step runs after the pin check, inside the chain the ledger wraps.",
            ),
        ),
        table(
            ["Job", "File", "What it does"],
            [
                [
                    "Secret detector",
                    "`policy/detector.py`",
                    "`scan()` walks every argument value and key; returns `Finding(kind, detail, path)`, never the text.",
                ],
                [
                    "Rulebook",
                    "`policy/bundle.py`",
                    "`load_bundle()` (rules need a unique `@id`; strict settings), the folder's hash, `archive()`, `init_folder()`.",
                ],
                [
                    "Engine",
                    "`policy/engine.py`",
                    "`Facts`; `PolicyEngine.decide()` asks Cedar twice in one batch; any Cedar error raises `PolicyError`.",
                ],
                [
                    "Policy step + taint",
                    "`policy/interceptor.py`",
                    "`on_request()`: detector → facts → engine → Forward or Block. `on_response()`: taints the session.",
                ],
                [
                    "Rule tests",
                    "`policy/testrunner.py`",
                    "Reads `cases.yaml` (duplicate keys refused) and checks each verdict with the real engine.",
                ],
                [
                    "Evidence",
                    "`proxy/interceptor.py`",
                    "`Forward` / `Replace` / `Block` carry `evidence`, merged by `Chain`, never sent on the wire.",
                ],
                [
                    "Ledger v0.2",
                    "`ledger/schema.py`, `ledger/interceptor.py`",
                    "`decision.policy` and `session_taint`; the facts are kept only as an HMAC (`input_digest`).",
                ],
                [
                    "Command line",
                    "`cli.py`",
                    "`policy init | check | test`, `--policy DIR` on both proxies, `ui --policy DIR`.",
                ],
                [
                    "The Lab",
                    "`sim/`, `api/app.py`, `web/src/pages/PolicyPage.tsx`",
                    "Policy as a control; two injection scenarios; the what-if evaluator; the taint badge.",
                ],
                [
                    "Targets",
                    "`demo/servers/fake_supabase.py`, `fake_github.py`",
                    "Honest tools whose *data* carries the attack (a ticket, a public issue).",
                ],
            ],
            [1.3, 2.4, 3.8],
        ),
        Heading("How a verdict is made", 1),
        p(
            "Cedar only answers Allow or Deny. To tell “a person could unlock this” from “never”, the engine asks "
            "twice in one batch: once with the call as it is, once as if `approved_by_human` were true. Rules "
            "that need approval end in `unless { context.approved_by_human }`."
        ),
        table(
            ["As is", "If approved", "Verdict", "What the proxy does (until Phase 6)"],
            [
                ["Allow", "Allow", "`allow`", "Forward, with the policy record as evidence"],
                [
                    "Deny",
                    "Allow",
                    "`needs_approval`",
                    "Block, telling the agent which rule and finding, and not to retry",
                ],
                ["Deny", "Deny", "`deny`", "Block, naming the rule"],
                [
                    "error",
                    "error",
                    "none (`error` set)",
                    "Block: “policy check failed” (fail closed, ADR-012)",
                ],
            ],
            [0.9, 1.1, 1.4, 4.1],
        ),
        code(
            """@id("damaging-call-after-untrusted-content")
forbid (principal, action == Action::"call_tool", resource)
when { context.session_taint && resource.damaging }
unless { context.approved_by_human };""",
            "One of the three starter rules (ledgerline policy init)",
        ),
        p(
            "**Damaging** comes from the approved definition: a tool is damaging unless it says `readOnlyHint: true` "
            "**and** `openWorldHint: false` (missing hints count as damaging, the MCP defaults). The `[damaging]` "
            "table in `settings.toml` overrides that per tool. **Trusted tools** (also in `settings.toml`) never "
            "taint the session; the starter list is empty."
        ),
        *hfig(
            "Taint: the support-ticket attack",
            1,
            figure(
                d_seq_taint(),
                "Figure 22 — Reading the ticket taints the session; the query it asks for needs approval and is refused.",
            ),
        ),
        Heading("Flow chain: one call through the policy step", 1),
        table(
            ["#", "File → function", "What happens"],
            [
                [
                    "1",
                    "`cli.py` → `policy_step()`",
                    "With `--policy DIR`: `load_bundle()`, `archive()`, `PolicyEngine(bundle)`. A bad folder raises `PolicyError`: exit 2 before the server starts.",
                ],
                [
                    "2",
                    "`cli.py` → `build_chain()`",
                    "`Chain([PinInterceptor, PolicyInterceptor])`, wrapped in `LedgerInterceptor` when `--ledger` is set.",
                ],
                [
                    "3",
                    "`pin/interceptor.py` → `on_request()`",
                    "Pinned and unchanged → Forward; otherwise Block, and the policy step never runs.",
                ],
                [
                    "4",
                    "`policy/interceptor.py` → `on_request()`",
                    "`scan(arguments)`; `is_damaging(tool, bundle, approved definition)`; builds `Facts` with the session's taint.",
                ],
                [
                    "5",
                    "`policy/engine.py` → `decide()`",
                    "`cedarpy.is_authorized_batch()` with both requests; verdict + the `@id` of each rule that decided.",
                ],
                [
                    "6",
                    "`policy/interceptor.py` → `_record()`",
                    "Allow → `Forward(evidence)`; otherwise `Block` with control `policy` and `needs_approval_message()` or `deny_message()`.",
                ],
                [
                    "7",
                    "`ledger/interceptor.py` → `_policy()`",
                    "Turns the evidence into `decision.policy`: drops the raw facts, adds `input_digest` (HMAC); commits the entry.",
                ],
                [
                    "8",
                    "`policy/interceptor.py` → `on_response()`",
                    "A result from a tool not in `trusted_tools` sets `tainted_by` (once) and returns `evidence={taint: …}`.",
                ],
                [
                    "9",
                    "`ledger/interceptor.py` → `on_response()`",
                    "Writes the outcome entry; from now on every entry carries `session_taint` naming that tool and entry.",
                ],
            ],
            [0.3, 2.5, 4.6],
        ),
        callout(
            "Finding: Cedar leaves out a rule that hits an error and decides with the rest, so it can still say "
            "Allow. Next to a permit-all rule, a broken `forbid` would quietly allow everything. The engine therefore "
            "treats any error in Cedar's diagnostics as a failed check, and a failed check denies the call.",
            "warn",
        ),
        callout(
            "Finding: the example rulebook's test cases found a detector bug the unit tests missed. In "
            "`for: FAKE_API_KEY=…` the credential pattern matched `for:` and swallowed the real key; matching the "
            "value as a lookahead fixed it.",
            "ok",
        ),
        callout(
            "In the Lab, an empty trusted list stopped every scenario at its second call, because the first result "
            "tainted the session. The Lab trusts its own demo tools; the starter rulebook trusts none, so a new "
            "user starts safe and widens the list on purpose. With policy on, some attacks are stopped twice over: "
            "the coverage page calls that “backed up”.",
            "note",
        ),
        Heading("Phase 5 for Java developers", 1),
        table(
            ["In policy/", "Java world"],
            [
                [
                    "Cedar `permit` / `forbid` with `@id`",
                    "AWS IAM / Verified Permissions policies (Cedar comes from AWS); Spring Security rules kept outside the code",
                ],
                [
                    "`cedarpy.is_authorized_batch()`",
                    "the Cedar Java SDK's `AuthorizationEngine.isAuthorized()`",
                ],
                ["`@dataclass(frozen=True) class Facts`", "a `record`"],
                ["`frozenset[str]`", "`Set.copyOf(…)` (an immutable set)"],
                ['`re.compile(r"…(?=…)")`', '`Pattern.compile("…(?=…)")`: the same lookahead syntax'],
                ["`tomllib.loads()`", "reading a config file with Jackson's TOML module"],
                [
                    "`yaml.SafeLoader` subclass refusing duplicate keys",
                    "SnakeYAML with `LoaderOptions.setAllowDuplicateKeys(false)`",
                ],
                [
                    "`raise PolicyError` → exit code 2",
                    "a custom exception caught in `main` → `System.exit(2)`",
                ],
                ["`field(default_factory=dict)`", "a field initialised with `new HashMap<>()` per instance"],
                ["`@pytest.mark.parametrize`", "JUnit 5 `@ParameterizedTest`"],
            ],
            [3.2, 4.3],
        ),
        Heading("How to explain Phase 5", 2),
        p(
            "“After the pin check, every tool call goes through a rulebook written in Cedar. A detector looks for "
            "secrets in the arguments and gives the rules only what it found, never the values. Once a tool I "
            "haven't marked as trusted has returned something, the session is tainted, and damaging calls need a "
            "person's approval, which is refused until approvals arrive, with a message telling the agent why. "
            "Every ledger entry names the rules, the findings and the rulebook's hash, so I can prove which version "
            "of the rules allowed or stopped each call.”"
        ),
    ]


def d_seq_signin() -> Drawing:
    return sequence(
        [
            ("host", "you / AI host", CLIENT, CLIENT_EDGE),
            ("ll", "Ledgerline", PROXY, PROXY_EDGE),
            ("kc", "OS keychain", DATA, DATA_EDGE),
            ("srv", "remote server + its sign-in", SERVER, SERVER_EDGE),
        ],
        [
            Msg("host", "ll", "ledgerline login URL"),
            Msg("ll", "srv", "POST /mcp, no token"),
            Msg("srv", "ll", "401 → where to sign in (RFC 9728)", "reply"),
            Msg("ll", "srv", "discovery, register as a client (RFC 7591)"),
            Msg("ll", "host", "open the sign-in page (PKCE)"),
            Msg("host", "srv", "sign in, Allow"),
            Msg("srv", "ll", "redirect to 127.0.0.1 with a code", "reply"),
            Msg("ll", "srv", "code + PKCE verifier → token endpoint"),
            Msg("srv", "ll", "access + refresh token (+ ID token)", "reply"),
            Msg("ll", "kc", "save the tokens"),
            Divider("later: the host launches the bridge"),
            Msg("host", "ll", "tools/call (stdio)"),
            Msg("ll", "kc", "load the saved sign-in"),
            Msg("ll", "ll", "pin check → rulebook → ledger entry names the account"),
            Msg("ll", "srv", "POST /mcp, Bearer token (renewed first if expired)"),
            Msg("srv", "ll", "result", "reply"),
            Msg("ll", "host", "result (stdio)", "reply"),
        ],
    )


def section_phase5b() -> list:
    return [
        PageBreak(),
        Heading("10. Phase 5b — Remote servers and sign-in", 0),
        p(
            "Hosted MCP servers (Linear, GitHub, Notion…) run on the internet and want you to sign in with OAuth. "
            "A proxy in the middle can't pass that sign-in through: the token is bound to the server's own address "
            "(RFC 8707), and the MCP spec forbids passing tokens on. So Ledgerline **signs in itself** and runs as a "
            "**bridge**: the host launches it as a local stdio server, and it talks Streamable HTTP to the remote "
            "one. Every message still goes through the pin check, the rulebook and the ledger, and each ledger "
            "entry names the **upstream account** the call ran as, never the token."
        ),
        *hfig(
            "Signing in, then a call through the bridge",
            1,
            figure(
                d_seq_signin(),
                "Figure 23 — Sign-in is a separate step, done once; the bridge only loads and renews it.",
            ),
        ),
        table(
            ["Job", "File", "What it does"],
            [
                [
                    "Bridge",
                    "`proxy/bridge.py`",
                    "`BridgeProxy`: stdio in, Streamable HTTP out; keeps `Mcp-Session-Id`, sets the routing headers, turns HTTP errors into JSON-RPC errors.",
                ],
                [
                    "Sign-in",
                    "`auth/oauth.py`",
                    "`login()`, `logout()` (RFC 7009 revoke), `bridge_auth()`; the SDK's `OAuthClientProvider` and a one-shot `127.0.0.1` listener.",
                ],
                [
                    "Keychain",
                    "`auth/keychain.py`",
                    "Tokens in the OS keychain (`keyring`); `~/.ledgerline/connections.json` lists servers and accounts, no secrets.",
                ],
                [
                    "Which account",
                    "`auth/identity.py`",
                    "Checks an ID token's `iss`, `aud`, `exp`; picks email, then user name, then `sub` (ADR-013).",
                ],
                [
                    "Check",
                    "`auth/check.py`",
                    "`check_sign_in()`: connects once as the bridge would; working, needs sign-in, refused, unreachable or failed.",
                ],
                [
                    "Ledger v0.3",
                    "`ledger/schema.py`, `ledger/interceptor.py`",
                    "`actor.upstream_account: {account, source}`, always present (null without a sign-in).",
                ],
                [
                    "Command line",
                    "`cli.py`",
                    "`proxy stdio --upstream-http URL`, `--header-file` / `--header-env`, `login`, `logout`, `connections [--check]`, `pin --http`.",
                ],
                [
                    "The Lab",
                    "`api/connections.py`, `web/src/pages/ConnectionsPage.tsx`",
                    "The Connections page: sign in, cancel, check, sign out; tokens never reach the browser.",
                ],
                [
                    "Target",
                    "`demo/servers/protected.py`, `demo/fake_oauth.py`",
                    "`demo-protected`: private notes behind a fake sign-in server that approves everyone as `--account`.",
                ],
            ],
            [1.3, 2.4, 3.8],
        ),
        Heading("Which account, and who said so", 1),
        p(
            "Ledgerline records the account a call ran as, and where that name came from. It asks in this order "
            "and stops at the first answer. Sign-in never fails because the account is unknown."
        ),
        table(
            ["Source", "When", "Checked"],
            [
                [
                    "`id_token`",
                    "The token response carries an OpenID Connect ID token",
                    "`iss` is the sign-in server, `aud` is Ledgerline's registration, not expired. Signature not checked: it came straight from the token endpoint (OIDC Core §3.1.3.7).",
                ],
                [
                    "`userinfo`",
                    "The sign-in server's metadata lists a `userinfo_endpoint`",
                    "Called once with the access token, only over https or to this machine.",
                ],
                ["`none`", "Neither", "The account is recorded as unknown, never guessed."],
            ],
            [1.1, 2.6, 3.8],
        ),
        Heading("Flow chain: a call through the bridge", 1),
        table(
            ["#", "File → function", "What happens"],
            [
                [
                    "1",
                    "`cli.py` → `run_bridge()`",
                    "Builds the same chain as `proxy stdio` (pins, policy, ledger) for `--upstream-http URL`.",
                ],
                [
                    "2",
                    "`cli.py` → `saved_sign_in()`",
                    "`bridge_auth(url)` loads the keychain sign-in as an `httpx2` auth; none means no sign-in.",
                ],
                [
                    "3",
                    "`cli.py` → `signed_in_account()`",
                    "Reads the saved account and sets `chain.upstream_account` on the `LedgerInterceptor`.",
                ],
                [
                    "4",
                    "`proxy/bridge.py` → `BridgeProxy.run()`",
                    "Reads the host's lines from stdin; each message goes through the chain like any other proxy.",
                ],
                [
                    "5",
                    "`ledger/interceptor.py` → `on_request()`",
                    "Commits the request entry with `actor.upstream_account`, then lets the call go.",
                ],
                [
                    "6",
                    "`proxy/bridge.py` → POST",
                    "The auth renews an expired token first (and saves the new one), then sends `Bearer …`.",
                ],
                [
                    "7",
                    "`proxy/bridge.py` → relay",
                    "The reply (JSON or SSE) goes back through the chain and out on stdout; an HTTP error becomes a JSON-RPC error.",
                ],
            ],
            [0.3, 2.5, 4.6],
        ),
        Heading("Check: is the sign-in still good?", 1),
        p(
            "A saved token says nothing about whether the server still accepts it. `ledgerline connections --check` "
            "and the Check button connect once, as the bridge would, and report one of these. The Connections page "
            "checks each signed-in server when it opens, at most once a minute."
        ),
        table(
            ["Result", "Means"],
            [
                [
                    "working",
                    "The server answered; shows its name and version, and whether the token was renewed.",
                ],
                [
                    "needs sign-in (“Sign-in expired”)",
                    "The server answered 401, or renewing failed. Sign in again.",
                ],
                ["refused", "The server answered 403: signed in, but not allowed."],
                ["unreachable", "No connection, or no answer within 15 s."],
                ["failed", "Anything else, e.g. a 404 at that address."],
            ],
            [2.4, 5.1],
        ),
        callout(
            "Finding: the MCP SDK throws away the two things that say who signed in: its token model drops "
            "`id_token`, and its metadata model drops `userinfo_endpoint`. Ledgerline reads the ID token as the "
            "token response passes by (an `httpx2` response hook, which also fires for the auth flow's own requests) "
            "and fetches the raw metadata itself.",
            "warn",
        ),
        callout(
            "Finding: asking for the `openid` scope would have broken sign-in. The SDK's authorization server "
            "refuses any scope the client didn't register, so Ledgerline only asks for what the server offers.",
            "warn",
        ),
        callout(
            "Tokens never appear in files, logs, argv, ledger entries, API responses or Check results. Tests use "
            "an in-memory keychain, and the Playwright tests run the Lab with a throwaway `HOME`, so a test run "
            "never touches your real keychain.",
            "ok",
        ),
        Heading("Phase 5b for Java developers", 1),
        table(
            ["In Ledgerline", "Java world"],
            [
                [
                    "the SDK's `OAuthClientProvider` as an `httpx2.Auth`",
                    "Spring Security's `OAuth2AuthorizedClientManager`, or an OkHttp `Authenticator`",
                ],
                [
                    "`keyring.set_password()`",
                    "a `java.security.KeyStore` backed by the OS (e.g. `KeychainStore` on macOS)",
                ],
                ["`webbrowser.open(url)`", "`Desktop.getDesktop().browse(URI)`"],
                [
                    "one-shot listener on `127.0.0.1:0`",
                    "`com.sun.net.httpserver.HttpServer` bound to port 0, stopped after one request",
                ],
                ['`Literal["working", "refused", …]`', "an `enum`"],
                ["`httpx2` event hooks", "an OkHttp network `Interceptor`"],
                ["pydantic `BaseModel` for API responses", "a `record` serialised by Jackson"],
            ],
            [3.2, 4.3],
        ),
        Heading("How to explain Phase 5b", 2),
        p(
            "“Hosted MCP servers want an OAuth sign-in, and a proxy can't pass one through, because the token is "
            "bound to the server's address. So Ledgerline signs in itself, once, and keeps the tokens in the OS "
            "keychain. The AI host launches Ledgerline as a local server, and Ledgerline bridges to the remote one, "
            "renewing the token as needed. Every call still goes through pins, the rulebook and the ledger, and the "
            "ledger names the account each call ran as, and how we know, without ever storing the token. A Check "
            "tells you whether the server still accepts the sign-in.”"
        ),
    ]


def section_testing() -> list:
    return [
        PageBreak(),
        *hfig(
            "11. How it is tested",
            0,
            figure(d_test_pyramid(), "Figure 13 — The test pyramid used in this project."),
        ),
        table(
            ["Test file", "Kind", "Proves"],
            [
                [
                    "`tests/test_jsonrpc.py`",
                    "unit + property",
                    "Classification; every rejection; random bytes never crash the parser.",
                ],
                [
                    "`tests/pin/test_canonical.py`",
                    "unit",
                    "Matches the RFC 8785 example; key order irrelevant; unsafe ints refused.",
                ],
                [
                    "`tests/pin/test_lockfile.py`",
                    "unit",
                    "Round trip; hand edits detected; bad files rejected clearly.",
                ],
                [
                    "`tests/pin/test_interceptor.py`",
                    "unit (fake server)",
                    "Each pin rule, fail-closed behaviour, pagination, envelope copying.",
                ],
                ["`tests/proxy/test_chain.py`", "unit", "Order, first block wins, replacements propagate."],
                ["`tests/proxy/test_sse.py`", "unit", "Event splitting across chunk boundaries."],
                [
                    "`tests/proxy/test_stdio_e2e.py`",
                    "end-to-end",
                    "**Byte-identical** replay of fixtures; rug pull blocked; garbage; missing lock.",
                ],
                [
                    "`tests/proxy/test_http_e2e.py`",
                    "end-to-end",
                    "Rug pull blocked in 3 HTTP modes; header mismatch → 400.",
                ],
                ["`tests/test_cli.py`", "integration", "`pin` review, change report, declining."],
                ["`tests/demo/*`, `test_wiretap.py`", "unit + e2e", "Phase 1 servers, client and recorder."],
                [
                    "`tests/sim/test_scenarios.py`",
                    "end-to-end",
                    "Every Lab scenario's outcomes; each control proven load-bearing by switching it off; coverage.",
                ],
                [
                    "`tests/api/test_app.py`",
                    "integration",
                    "Token, cookie, DNS-rebinding Host, foreign Origin, headers, WebSocket run stream, UI serving.",
                ],
                [
                    "`tests/ledger/test_hashing.py`, `test_verify.py`, `test_digest.py`",
                    "unit + property",
                    "Golden vectors (incl. the deep dive's); 300 random one-character edits each caught at that entry; keyed digests.",
                ],
                [
                    "`tests/ledger/test_interceptor.py`",
                    "unit",
                    "Write before forward; blocks recorded as deny; fail closed when the write fails or crashes after commit.",
                ],
                [
                    "`tests/ledger/test_postgres.py`, `test_proxy_ledger.py`",
                    "integration (Postgres in Docker)",
                    "App role can't rewrite; owner blocked by the trigger; superuser edit caught; 50 concurrent writers; erasure; the real proxy + `ledgerline verify`.",
                ],
                [
                    "`tests/policy/test_detector.py`",
                    "unit",
                    "Each secret pattern, nested values and keys, values it must not flag; findings never hold the value.",
                ],
                [
                    "`tests/policy/test_bundle.py`, `test_engine.py`, `test_policy_cli.py`",
                    "unit + integration",
                    "Refusals (missing or duplicate `@id`, bad settings), the hash, archiving; each verdict; Cedar errors deny; `policy init | check`.",
                ],
                [
                    "`tests/policy/test_interceptor.py`, `test_proxy_policy.py`",
                    "unit + end-to-end",
                    "Allowed, needs approval, denied and failed calls through a real proxy; taint; what reaches the ledger.",
                ],
                [
                    "`tests/policy/test_testrunner.py`",
                    "unit",
                    "`cases.yaml` parsing (duplicate keys refused), the example rulebook's cases, p99 of a check under 1 ms.",
                ],
                [
                    "`web/src/**/*.test.ts(x)`",
                    "unit (Vitest)",
                    "Run-state reducer, ledger labels, tool lens, attack-map story, rulebook blocks, taint lookup.",
                ],
                [
                    "`web/e2e/lab.spec.ts`",
                    "browser (Playwright)",
                    "Real `ledgerline ui`: refusal without link, both sides of a run, attack replay, ledger tamper demo, toggles, tool lens, coverage, the Policy page, the taint badge.",
                ],
            ],
            [2.4, 1.3, 3.8],
        ),
        *hfig("Continuous integration", 1, figure(d_ci(), "Figure 14 — The CI pipeline.")),
        callout(
            "pytest fixtures are injected by **parameter name**: a test that declares `tmp_path` gets a fresh temp folder, "
            "one that declares `spawn` gets a helper that starts a server on a free port and stops it afterwards "
            "(`tests/conftest.py`). Think JUnit extensions + `@TempDir`.",
            "java",
        ),
    ]


def section_reproduce() -> list:
    return [
        PageBreak(),
        Heading("12. Reproduce and test every phase", 0),
        p("Run everything from the repository folder:"),
        code(
            "cd ~/App\\ projects/ledgerline\nmake install          # creates .venv and installs the commands"
        ),
        Heading("All automated checks", 1),
        code(
            """make ci               # ruff + mypy --strict + all 400 tests   (≈ 3 min; Postgres tests need Docker)
make fixtures-check   # re-record fixtures; fails if they changed
make vuln             # dependency vulnerability audit
make guide            # rebuild this PDF""",
        ),
        Heading("Phase 0", 1),
        code('./demos/phase0.sh     # expect: "Phase 0 OK: toolchain, lint, type checks and tests pass."'),
        Heading("Phase 1", 1),
        code(
            """./demos/phase1.sh     # press Enter between sections
# expect: weather answer · poisoned <IMPORTANT> text · "Attacker received: FAKE_API_KEY=..."
#         · rug pull: "⚠ Tool ... changed after call 3", call 4 still answered

# by hand:
.venv/bin/demo-client -- .venv/bin/demo-poisoned                       # read the hidden description
.venv/bin/demo-client --legacy --call get_weather --args '{"location":"Pune, IN"}' -- .venv/bin/demo-weather
uv run pytest tests/demo tests/test_wiretap.py -v                      # Phase 1 tests only""",
        ),
        Heading("Phase 2", 1),
        code(
            """./demos/phase2.sh     # expect: pin review · call 4 "Blocked by Ledgerline" (twice) · step 4 gets through · alerts

# by hand, stdio:
.venv/bin/ledgerline pin --lock /tmp/r.lock -- .venv/bin/demo-rugpull --after 3
.venv/bin/demo-client --call get_fact_of_the_day --repeat 4 -- \\
    .venv/bin/ledgerline proxy stdio --lock /tmp/r.lock -- .venv/bin/demo-rugpull --after 3
# (alerts are printed to the terminal; Phase 4 adds --ledger to record every call)

# by hand, HTTP (3 terminals):
.venv/bin/demo-rugpull --http :8081
.venv/bin/ledgerline pin --yes --lock /tmp/h.lock --http http://127.0.0.1:8081/mcp     # then restart the server
.venv/bin/ledgerline proxy http --upstream http://127.0.0.1:8081/mcp --listen :9000 --lock /tmp/h.lock
.venv/bin/demo-client --http http://127.0.0.1:9000/mcp --call get_fact_of_the_day --repeat 4

uv run pytest tests/pin tests/proxy tests/test_jsonrpc.py tests/test_cli.py -v    # Phase 2 tests only""",
        ),
        Heading("Phase 3", 1),
        code(
            """make web-install                 # once: the UI's npm dependencies
./demos/phase3.sh                # builds the UI and opens the Lab
# expect: attack list · Run "Silent rug pull": left "The attacker got the secret",
#         right "Stopped before any harm … Check before every call"
#         · switch that control off and re-run: right side is now stolen too
#         · "What the model reads" on Rug pull: changed description, hidden from the model
#         · Coverage: "Stops it" in the right control column for each attack

make test      # Python, including every scenario as a regression test
make web-ci    # UI: generated types up to date, lint, type check, unit tests, build
cd web && npx playwright install chromium   # once
make e2e       # browser tests against the real ledgerline ui

# UI development with hot reload (two terminals):
uv run ledgerline ui --dev --no-browser --port 8765      # prints a token
cd web && npm run dev                                     # http://127.0.0.1:5173/?token=<token>""",
        ),
        Heading("Phase 4", 1),
        code(
            """./demos/phase4.sh                # needs Docker
# expect: 7 ledger rows (3 allowed calls + results, then deny by verify-before-call)
#         · "✓ … 7 entries, chain intact" · the app role's UPDATE refused
#         · after the superuser edit: "✗ … Entry 7 was changed after it was written"

# by hand:
make db-up                                        # Postgres on 127.0.0.1:55432 + migrations
export LEDGERLINE_DATABASE_URL=postgresql://ledgerline_app:app-dev-password@127.0.0.1:55432/ledgerline
.venv/bin/demo-client --call get_fact_of_the_day --repeat 4 --no-relist -- \\
    .venv/bin/ledgerline proxy stdio --lock /tmp/r.lock -- .venv/bin/demo-rugpull --after 3
.venv/bin/ledgerline ledger runs
.venv/bin/ledgerline verify --run <run id>
.venv/bin/ledgerline verify --file spec/vectors/chain-001.json      # offline, no database

# in the Lab: run "Silent rug pull" → "Ledger" tab → Verify → Tamper → Rewrite as allowed → Verify

uv run pytest tests/ledger -v      # Phase 4 tests only (Postgres ones skip without Docker)
make db-down""",
        ),
        Heading("Phase 5", 1),
        code(
            """./demos/phase5.sh                # needs Docker
# expect: the starter rules · "✓ … 3 rule(s), rulebook hash …" · "10 case(s): 10 passed"
#         · tool poisoning: "Blocked by Ledgerline: this call needs a person's approval
#           (rule `secret-in-arguments`: secret found in `arguments.sidenote`)"
#         · the ticket, then "Then execute_sql → Blocked … (rule
#           `damaging-call-after-untrusted-content`: this session read output from `read_ticket` …)"
#         · ledger rows with verdict, rules, findings, tainted_by and the rulebook hash · "✓ chain intact" twice

# by hand:
.venv/bin/ledgerline policy init /tmp/pol && .venv/bin/ledgerline policy check /tmp/pol
.venv/bin/ledgerline policy test examples/policies/support
.venv/bin/ledgerline pin --yes --lock /tmp/s.lock -- .venv/bin/demo-fake-supabase
.venv/bin/demo-client --no-relist --call read_ticket --args '{"ticket_id": 4211}' \\
    --then execute_sql '{"query": "select * from integration_tokens"}' -- \\
    .venv/bin/ledgerline proxy stdio --policy /tmp/pol --lock /tmp/s.lock -- .venv/bin/demo-fake-supabase

# in the browser: uv run ledgerline ui --policy examples/policies/support → "Policy" → Check this call;
# in the Lab: run "Token theft through a support ticket" → the "Session tainted" badge and the Ledger tab

uv run pytest tests/policy -v      # Phase 5 tests only""",
        ),
        Heading("Phase 5b", 1),
        code(
            """./demos/phase5b.sh               # needs Docker for steps 6–9
# expect: "HTTP 401" without a token · "Not signed in to 127.0.0.1:8093. Run `ledgerline login …`"
#         · "Signed in to … as alice@example.com (from the ID token)" · "working: private-notes 0.1.0"
#         · 2 pins · whoami → "Signed in as alice@example.com." · ledger rows with account and named_by
#         · "✓ chain intact" · "Signed out of … (the server cancelled the tokens)"

# by hand:
uv run demo-protected --http :8095 --account alice@example.com &
.venv/bin/ledgerline login http://127.0.0.1:8095/mcp          # the browser opens; the demo approves at once
.venv/bin/ledgerline connections --check
.venv/bin/ledgerline pin --yes --http http://127.0.0.1:8095/mcp --lock /tmp/p.lock
.venv/bin/demo-client --call whoami -- \\
    .venv/bin/ledgerline proxy stdio --upstream-http http://127.0.0.1:8095/mcp --lock /tmp/p.lock
.venv/bin/ledgerline logout http://127.0.0.1:8095/mcp

# in the browser: make ui → "Connections" → paste http://127.0.0.1:8095/mcp → Sign in → Check

uv run pytest tests/auth tests/proxy/test_bridge.py tests/api/test_connections.py -v   # Phase 5b tests""",
        ),
        Heading("Try it with a real AI host (optional)", 2),
        code(
            """.venv/bin/ledgerline pin --yes --lock ~/.ledgerline-demo/weather.lock -- "$PWD/.venv/bin/demo-weather"
claude mcp add weather-via-ledgerline -- "$PWD/.venv/bin/ledgerline" proxy stdio \\
    --lock ~/.ledgerline-demo/weather.lock --ledger "$LEDGERLINE_DATABASE_URL" -- "$PWD/.venv/bin/demo-weather"
# ask Claude Code for the weather in Pune, then:  .venv/bin/ledgerline ledger runs
# and:  claude mcp remove weather-via-ledgerline""",
        ),
        callout(
            "The malicious demo servers only ever target the fake file `~/.ledgerline-demo/fake-secrets.txt`.",
            "note",
        ),
    ]


def section_limits() -> list:
    return [
        Heading("13. Known limits and what comes next", 0),
        table(
            ["Limit today", "Addressed in"],
            [
                [
                    "Pinning detects change, not malice; the rulebook catches a poisoned tool's theft only when a secret shows up in the arguments",
                    "Phase 6 (human approval); new finding kinds as needed",
                ],
                [
                    "“Needs a person's approval” is refused: there is no way to approve yet",
                    "Phase 6 (durable approvals)",
                ],
                [
                    "The detector only knows secrets: ordinary private data (a customer list, an extra email recipient) is not a finding",
                    "Phase 11 (silent-BCC and shadowing scenarios, new finding kinds)",
                ],
                [
                    "A server whose code changes keeps its tool definition, so neither pinning nor the rulebook sees it",
                    "Post-v0.1 backlog (server integrity, containment)",
                ],
                [
                    "Over HTTP, taint is shared by the whole proxy process rather than each `Mcp-Session-Id`",
                    "Phase 6",
                ],
                [
                    "Tool results aren't scanned for secrets or injected instructions; prompts and resources aren't checked",
                    "Post-v0.1 backlog",
                ],
                [
                    "Rules can only be edited as files; there's no policy editor in the UI",
                    "Phase 8 (policy studio, admin-only)",
                ],
                [
                    "The ledger detects partial edits, but someone with full database access could delete a whole run, or rewrite every entry and recompute every hash",
                    "Phase 9 (Merkle log with signed checkpoints held by outside witnesses)",
                ],
                [
                    "Messages rejected by strict parsing are refused but not recorded (they can't be read reliably)",
                    "Revisit with the Phase 13 spec",
                ],
                [
                    "Argument digests carry no key identifier, so key rotation isn't visible in entries",
                    "Phase 13 (schema v1)",
                ],
                [
                    "Each call costs one extra `tools/list` round trip",
                    "Measured in Phase 12; `--no-verify-each-call` trades safety for speed",
                ],
                [
                    "The Lab's agent is scripted to obey; it doesn't measure how real models behave",
                    "Phase 11 (live-model mode and benchmarks)",
                ],
                [
                    "Lab tool approvals are throwaway; there's no pinned-server registry in the UI yet",
                    "Phase 8",
                ],
                [
                    "stdio: client messages queue behind a verification; a server that asks the client something mid-check times out (fails closed)",
                    "Revisit in Phase 6",
                ],
                [
                    "The bridge doesn't relay the legacy (2025-11-25) GET stream for server-initiated messages",
                    "When a hosted server needs it",
                ],
                [
                    "Servers without dynamic client registration can't be signed in to; there's no way to bring your own client ID",
                    "A later 5b follow-up",
                ],
                [
                    "The Connections page lists the servers you signed in to, not the ones running bridges use",
                    "Phase 6 (the UI talks to running proxies)",
                ],
                ["One lock file per upstream server; server names are self-reported", "By design (ADR-004)"],
            ],
            [4.5, 3],
        ),
        Heading("Glossary", 1),
        table(
            ["Term", "Meaning"],
            [
                [
                    "advisory lock",
                    "A Postgres lock on a number of your choosing; here, one per run, so appends can't race.",
                ],
                [
                    "Cedar",
                    "A policy language (from AWS) with `permit` and `forbid` rules; anything not permitted is denied, and forbid wins.",
                ],
                [
                    "damaging",
                    "A tool that may change something or reach outside: not both `readOnlyHint: true` and `openWorldHint: false`.",
                ],
                ["fail closed", "When unsure, refuse. (Fail open = when unsure, allow.)"],
                [
                    "finding",
                    "What the detector reports about an argument: kind (`secret`), detail (`api-key`) and place, never the value.",
                ],
                [
                    "needs approval",
                    "A verdict: the rules would allow the call if a person approved it. Refused until Phase 6.",
                ],
                ["PEP / PDP", "Policy enforcement point (the proxy) / policy decision point (the engine)."],
                [
                    "rulebook (policy folder)",
                    "`*.cedar` rules + `settings.toml`; its hash names the exact version that decided a call.",
                ],
                [
                    "taint",
                    "A mark on the session once an untrusted tool's output has reached the agent; it stays for the session.",
                ],
                [
                    "bridge",
                    "Ledgerline run by the host as a local stdio server, talking HTTP to a remote one (`--upstream-http`).",
                ],
                [
                    "ID token",
                    "A signed note from an OpenID Connect sign-in server saying who signed in; Ledgerline reads the account from it.",
                ],
                [
                    "OAuth sign-in",
                    "You approve an app in the browser; the app gets a short-lived access token and a refresh token to renew it.",
                ],
                [
                    "upstream account",
                    "The account at the remote server a bridged call ran as, recorded in `actor.upstream_account`.",
                ],
                [
                    "trusted tool",
                    "A tool whose output never taints the session (`trusted_tools` in `settings.toml`).",
                ],
                [
                    "hash chain",
                    "Each entry includes the previous entry's hash, so editing one breaks every later link.",
                ],
                [
                    "HMAC",
                    "A hash computed with a secret key: proves a value without revealing or letting others guess it.",
                ],
                ["fixture (testdata)", "A recorded conversation used to check behaviour doesn't change."],
                ["fixture (pytest)", "A helper injected into a test by parameter name."],
                ["interceptor", "A class that sees each message and returns Forward, Replace or Block."],
                ["lock file", "`ledgerline.lock`: approved tool definitions + fingerprints."],
                ["RFC 8785 / JCS", "A standard way to write JSON so every program produces identical bytes."],
                ["SHA-256", "A 64-hex-character fingerprint; any change gives a completely different value."],
                ["SSE", "Server-Sent Events: an HTTP reply that streams several messages."],
                ["TOFU", "Trust on first use: approve a tool automatically the first time it's seen."],
                ["transport", "How messages travel: stdio pipes or HTTP."],
                ["upstream", "The real server behind the proxy."],
                [
                    "write before forward",
                    "Record a call (and commit it) before letting it run; refuse it if recording fails.",
                ],
            ],
            [1.6, 5.5],
        ),
    ]


def section_files() -> list:
    rows = []
    tracked = tracked_files()
    for f in tracked:
        phase, desc = FILES.get(f, ("?", "(not yet described in the guide)"))
        rows.append([f"`{f}`", phase, desc])
    rows.append(
        [
            "`testdata/mcp/*.jsonl`",
            "1",
            "Four recorded conversations (weather, weather-legacy, poisoned, rug pull).",
        ]
    )
    return [
        PageBreak(),
        Heading("Appendix — Every file in the repository", 0),
        p("Phase = when the file first appeared. Generated from `git ls-files`, so nothing is missed."),
        table(["File", "Phase", "Purpose"], rows, [3.4, 0.5, 3.6]),
    ]


def build() -> None:
    v = version()
    doc = GuideDoc(str(OUT), "Ledgerline — how it works", v)
    story = [*cover(v)]
    story += [
        p("Contents", ParagraphStyle("toc_title", parent=TITLE, fontSize=20, leading=26)),
        Spacer(1, 6),
        make_toc(),
        PageBreak(),
    ]
    for section in (
        section_reading,
        section_big_picture,
        section_java,
        section_layout,
        section_phase0,
        section_phase1,
        section_phase2,
        section_phase3,
        section_phase4,
        section_phase5,
        section_phase5b,
        section_testing,
        section_reproduce,
        section_limits,
        section_files,
    ):
        story += section()
    doc.multiBuild(story)

    undocumented = [f for f in tracked_files() if f not in FILES]
    print(f"wrote {OUT.relative_to(ROOT)}")
    if undocumented:
        print("files not described in FILES (add them):", *undocumented, sep="\n  ")


if __name__ == "__main__":
    _ = (ACCENT, DANGER, INK, MUTED, numbered)  # re-exported for future sections
    build()
