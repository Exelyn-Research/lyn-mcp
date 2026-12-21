# AGENTS.md — lyn-mcp

## Project

`lyn-mcp` is a Lyn 1.2.0 SDK and starter for MCP servers over stdio JSON-RPC
2.0. The core protocol is in `src/protocol.lyn`; the stdio server and workspace
tools are in `src/server.lyn`; the runnable starter is
`examples/workspace_mcp/src/main.lyn`.

## Build and verify

```sh
lyn doctor
lyn verify src/
lyn test src/ --asan
lyn build examples/workspace_mcp/src/main.lyn -o build/workspace_mcp --release
python3 tests/mcp_stdio_test.py
```

Build commands that import local modules run from the repository root. The
starter imports `server`, which resolves to `src/server.lyn` and transitively
`src/protocol.lyn`.

## Rules

- Keep the transport newline-delimited JSON-RPC 2.0 on stdin/stdout.
- Preserve request id types when returning responses.
- Reject absolute paths, backslash paths, and `..` segments before touching the
  filesystem.
- Return `-32602` for malformed required tool arguments.
- Keep release binaries below 150 KB; do not add runtime dependencies beyond
  libc/libm.
- Every behavior change needs an inline `test "..." { ... }` block and an
  end-to-end check in `tests/mcp_stdio_test.py`.
