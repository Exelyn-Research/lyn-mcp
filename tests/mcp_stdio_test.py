#!/usr/bin/env python3
"""End-to-end stdio JSON-RPC test for the workspace MCP starter."""

import json
import os
import select
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STARTER = ROOT / "examples" / "workspace_mcp" / "src" / "main.lyn"
LYN = os.environ.get("LYN", "lyn")
MAX_BINARY_BYTES = 150 * 1024


class Failure(Exception):
    pass


def check(condition, message):
    if not condition:
        raise Failure(message)


def build_binary(tmp):
    binary = Path(tmp) / "workspace_mcp"
    result = subprocess.run(
        [LYN, "build", str(STARTER), "-o", str(binary), "--release"],
        cwd=str(ROOT),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        raise Failure("starter build failed:\n%s\n%s" %
                      (result.stdout, result.stderr))
    check(binary.is_file(), "starter binary was not produced")
    size = binary.stat().st_size
    check(size < MAX_BINARY_BYTES,
          "starter binary is %d bytes; expected < %d" % (size, MAX_BINARY_BYTES))
    return binary, size


def make_workspace(tmp):
    root = Path(tmp) / "workspace"
    (root / "src").mkdir(parents=True)
    (root / "src" / "nested").mkdir()
    (root / "README.md").write_text("lyn-mcp workspace\nneedle in readme\n", encoding="utf-8")
    (root / "src" / "main.lyn").write_text(
        "fn main() -> int {\n    return 0\n}\n", encoding="utf-8")
    (root / "src" / "nested" / "deep.txt").write_text(
        "deep needle\n", encoding="utf-8")
    outside = Path(tmp) / "secret.txt"
    outside.write_text("outside-secret\n", encoding="utf-8")
    return root


class Server:
    def __init__(self, binary, workspace, cwd):
        self.proc = subprocess.Popen(
            [str(binary)],
            cwd=str(cwd),
            env=dict(os.environ, LYN_MCP_WORKSPACE=str(workspace)),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

    def send(self, message):
        self.proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
        self.proc.stdin.flush()

    def send_raw(self, text):
        self.proc.stdin.write(text + "\n")
        self.proc.stdin.flush()

    def receive(self, timeout=3.0):
        ready, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if not ready:
            raise Failure("timed out waiting for a JSON-RPC response")
        line = self.proc.stdout.readline()
        if not line:
            raise Failure("server closed stdout: %s" % self.proc.stderr.read())
        try:
            return json.loads(line)
        except json.JSONDecodeError as exc:
            raise Failure("invalid JSON response %r: %s" % (line, exc))

    def receive_none(self, timeout=0.25):
        ready, _, _ = select.select([self.proc.stdout], [], [], timeout)
        check(not ready, "server emitted a response for a notification")

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            raise Failure("server did not exit after stdin closed")
        stderr = self.proc.stderr.read()
        check(self.proc.returncode == 0,
              "server exited with %d: %s" % (self.proc.returncode, stderr))
        check(stderr == "", "server wrote to stderr: %r" % stderr)


def request(server, request_id, method, params=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    server.send(message)
    return server.receive()


def result_text(response):
    return response["result"]["content"][0]["text"]


def run():
    with tempfile.TemporaryDirectory(prefix="lyn-mcp-test-") as tmp:
        binary, size = build_binary(tmp)
        workspace = make_workspace(tmp)
        server = Server(binary, workspace, tmp)
        try:
            init = request(server, 1, "initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "lyn-mcp-test", "version": "0.1.0"},
            })
            check(init["jsonrpc"] == "2.0" and init["id"] == 1,
                  "initialize envelope mismatch: %r" % init)
            result = init["result"]
            check(result["protocolVersion"] == "2024-11-05",
                  "protocol version mismatch: %r" % result)
            check(result["serverInfo"]["name"] == "lyn-mcp",
                  "server name mismatch: %r" % result)
            check(result["serverInfo"]["version"] == "0.1.0",
                  "server version mismatch: %r" % result)
            for capability in ("tools", "resources", "prompts"):
                check(capability in result["capabilities"],
                      "missing capability %s" % capability)

            server.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            server.receive_none()

            ping = request(server, "ping-id", "ping")
            check(ping["id"] == "ping-id" and ping["result"] == {},
                  "ping must preserve the string id: %r" % ping)

            listed = request(server, 2, "tools/list")
            tools = listed["result"]["tools"]
            names = [tool["name"] for tool in tools]
            check(names == ["read_file", "list_dir", "search_text"],
                  "unexpected tools: %r" % names)
            check(all("inputSchema" in tool for tool in tools),
                  "tool schemas are missing")

            read = request(server, 3, "tools/call", {
                "name": "read_file", "arguments": {"path": "README.md"}})
            check(read["result"]["isError"] is False,
                  "read_file failed: %r" % read)
            check("needle in readme" in result_text(read),
                  "read_file returned the wrong content")

            listing = request(server, 4, "tools/call", {
                "name": "list_dir", "arguments": {"path": "src"}})
            listing_text = result_text(listing)
            check("nested" in listing_text and "main.lyn" in listing_text,
                  "list_dir missing entries: %r" % listing_text)

            search = request(server, 5, "tools/call", {
                "name": "search_text", "arguments": {"query": "needle"}})
            hits = json.loads(result_text(search))
            paths = sorted(hit["path"] for hit in hits)
            check("README.md" in paths and "src/nested/deep.txt" in paths,
                  "search_text missed matches: %r" % paths)
            check(all(hit["line"] >= 1 for hit in hits),
                  "search_text line numbers are invalid")

            traversal = request(server, 6, "tools/call", {
                "name": "read_file", "arguments": {"path": "../secret.txt"}})
            check(traversal["result"]["isError"] is True,
                  "path traversal was accepted")
            check("outside-secret" not in result_text(traversal),
                  "path traversal leaked outside content")

            absolute = request(server, 7, "tools/call", {
                "name": "read_file", "arguments": {"path": "/etc/passwd"}})
            check(absolute["result"]["isError"] is True,
                  "absolute path was accepted")

            missing = request(server, 8, "tools/call", {
                "name": "read_file", "arguments": {}})
            check(missing["error"]["code"] == -32602,
                  "missing required path must return -32602: %r" % missing)

            wrong_type = request(server, 9, "tools/call", {
                "name": "read_file", "arguments": {"path": 42}})
            check(wrong_type["error"]["code"] == -32602,
                  "non-string path must return -32602: %r" % wrong_type)

            unknown_tool = request(server, 10, "tools/call", {
                "name": "delete_everything", "arguments": {}})
            check(unknown_tool["error"]["code"] == -32602,
                  "unknown tool must return -32602: %r" % unknown_tool)

            malformed_args = request(server, 18, "tools/call", {
                "name": "list_dir", "arguments": []})
            check(malformed_args["error"]["code"] == -32602,
                  "non-object arguments must return -32602: %r" % malformed_args)

            malformed_params = request(server, 19, "tools/list", [])
            check(malformed_params["error"]["code"] == -32602,
                  "non-object params must return -32602: %r" % malformed_params)

            resources = request(server, 11, "resources/list")
            uris = [item["uri"] for item in resources["result"]["resources"]]
            check("workspace://README.md" in uris,
                  "resources/list missed README.md: %r" % uris)

            read_resource = request(server, 12, "resources/read", {
                "uri": "workspace://README.md"})
            check("needle in readme" in
                  read_resource["result"]["contents"][0]["text"],
                  "resources/read returned the wrong content")

            resource_traversal = request(server, 13, "resources/read", {
                "uri": "workspace://../secret.txt"})
            check(resource_traversal["error"]["code"] == -32602,
                  "resource traversal must return -32602")

            prompts = request(server, 14, "prompts/list")
            check(prompts["result"]["prompts"] == [],
                  "prompt catalog must be empty")

            server.send_raw("not-json")
            parse_error = server.receive()
            check(parse_error["error"]["code"] == -32700,
                  "malformed JSON must return -32700: %r" % parse_error)

            server.send({"jsonrpc": "1.0", "id": 15, "method": "ping"})
            invalid = server.receive()
            check(invalid["error"]["code"] == -32600,
                  "wrong jsonrpc must return -32600: %r" % invalid)

            missing_method = request(server, 16, "")
            check(missing_method["error"]["code"] == -32600,
                  "missing method must return -32600: %r" % missing_method)

            unknown = request(server, 17, "does/not/exist")
            check(unknown["error"]["code"] == -32601,
                  "unknown method must return -32601: %r" % unknown)

            check(size < MAX_BINARY_BYTES,
                  "binary size regression: %d bytes" % size)

            server.close()
            server = None
            print("mcp stdio ok: %d bytes, lifecycle/tools/resources/errors verified" %
                  size)
        finally:
            if server is not None:
                try:
                    server.proc.kill()
                except Exception:
                    pass


if __name__ == "__main__":
    try:
        run()
    except Failure as exc:
        print("mcp stdio test: FAIL: %s" % exc, file=sys.stderr)
        sys.exit(1)
