# lyn-mcp

Contract-verified Model Context Protocol servers in Lyn, over newline-delimited
stdio JSON-RPC 2.0.

`lyn-mcp` is a small SDK and starter template for exposing workspace tools to
MCP clients. It compiles to a native executable through Lyn 1.2.0 and its C99
runtime, has no managed runtime, and keeps path handling and JSON-RPC error
construction inside the protocol boundary.

## Requirements

- Lyn `1.2.0` (`lyn doctor`)
- A C11 compiler (`cc`, `gcc`, or `clang`)
- Linux or macOS

## Build the starter

From the repository root:

```sh
lyn doctor
mkdir -p build
lyn build examples/workspace_mcp/src/main.lyn -o build/workspace_mcp --release
ls -lh build/workspace_mcp
```

The release binary is a stripped native executable of approximately 139 KiB
(142,360 bytes), below the 150 KB target on this machine. It uses the standard
Lyn C99 runtime; there is no Node, Python, or package-manager runtime in the
server, and the MCP transport itself uses only libc stdio.

Run it directly and speak JSON-RPC over stdin/stdout:

```sh
LYN_MCP_WORKSPACE="$PWD" ./build/workspace_mcp
```

The workspace root defaults to the process working directory. Set
`LYN_MCP_WORKSPACE` to point the server at another directory.

## Protocol surface

The server implements MCP lifecycle and the tools/resources/prompts
capabilities.

| Method | Behavior |
| --- | --- |
| `initialize` | Negotiates protocol version and advertises `tools`, `resources`, and `prompts` |
| `notifications/initialized` | Accepted without a response |
| `ping` | Returns an empty result |
| `tools/list` | Returns `read_file`, `list_dir`, and `search_text` schemas |
| `tools/call` | Executes a workspace tool |
| `resources/list` | Lists text files under `workspace://` |
| `resources/read` | Reads a `workspace://` file |
| `prompts/list` | Returns an empty prompt catalog |

JSON-RPC errors use stable codes:

```text
-32700  Parse error
-32600  Invalid Request
-32601  Method not found
-32602  Invalid params
-32603  Internal error
```

Request ids are extracted as raw JSON values, so numeric and string ids
round-trip without type coercion. Tool execution failures return
`{"content":[...],"isError":true}`; malformed required arguments return
`-32602`.

## Workspace tools

### `read_file`

Reads a UTF-8 file relative to the workspace.

```json
{"name":"read_file","arguments":{"path":"src/main.lyn"}}
```

### `list_dir`

Lists a directory relative to the workspace. Omit `path` for the root.

```json
{"name":"list_dir","arguments":{"path":"src"}}
```

### `search_text`

Searches text files recursively and returns JSON matches with `path`, `line`,
and `text`.

```json
{"name":"search_text","arguments":{"query":"requires","path":"src"}}
```

## Security model

- `safe_relative` rejects absolute paths, Windows separators, and any `..`
  segment.
- A `WorkspacePath` value carries the invariant `safe_relative(rel)`.
- Tool and resource reads pass through `resolve_path`, whose precondition is
  `safe_relative(rel)`.
- Traversal attempts return `isError:true` for tools and `-32602` for
  `resources/read`.
- The server never writes to the filesystem.
- The transport is newline-delimited JSON; responses are flushed after every
  line so MCP clients do not block.

## Claude Desktop

Add the server to `claude_desktop_config.json`:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "lyn-workspace": {
      "command": "/absolute/path/to/lyn-mcp/build/workspace_mcp",
      "args": [],
      "env": {
        "LYN_MCP_WORKSPACE": "/absolute/path/to/workspace"
      }
    }
  }
}
```

## Cursor

Add the server to `.cursor/mcp.json` in the project, or to the global Cursor MCP
configuration:

```json
{
  "mcpServers": {
    "lyn-workspace": {
      "command": "/absolute/path/to/lyn-mcp/build/workspace_mcp",
      "args": [],
      "env": {
        "LYN_MCP_WORKSPACE": "/absolute/path/to/workspace"
      }
    }
  }
}
```

## OpenCode

Add a local MCP server to `opencode.json`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "lyn-workspace": {
      "type": "local",
      "command": [
        "/absolute/path/to/lyn-mcp/build/workspace_mcp"
      ],
      "enabled": true,
      "environment": {
        "LYN_MCP_WORKSPACE": "/absolute/path/to/workspace"
      }
    }
  }
}
```

Use the absolute binary path. Restart the client after changing MCP
configuration.

## Verification

```sh
lyn verify src/
lyn test src/ --asan
python3 tests/mcp_stdio_test.py
```

`tests/mcp_stdio_test.py` builds the starter into a temporary directory, starts
it over pipes, and exercises lifecycle, capability negotiation, ids, tools,
resources, malformed requests, path traversal, and clean shutdown.

## Layout

```text
src/protocol.lyn                  JSON-RPC envelopes, ids, capabilities, errors
src/server.lyn                    stdio loop, tool dispatch, resources, guards
examples/workspace_mcp/src/main.lyn
tests/mcp_stdio_test.py
lyn.toml
```

## License

Copyright 2026 Exelyn-Research. Apache-2.0.
