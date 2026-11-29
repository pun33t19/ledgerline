"""Signing in to remote MCP servers (Phase 5b, ADR-010).

Sign-in is an explicit step (``ledgerline login URL``); the bridge only ever
uses a saved sign-in and renews it silently, never opening a browser itself.
Tokens live in the OS keychain, never in a file, a log, argv or the ledger.
"""
