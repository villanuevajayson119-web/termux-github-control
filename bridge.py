#!/usr/bin/env python3
"""Read-only stdio MCP bridge for an explicitly allowlisted Termux workspace."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_LINE_BYTES = 1_048_576
MAX_FILE_BYTES = 200_000
MAX_DIRECTORY_ENTRIES = 200
TEXT_SUFFIXES = {
    ".css",
    ".html",
    ".js",
    ".json",
    ".md",
    ".py",
    ".sh",
    ".toml",
    ".ts",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}
BLOCKED_NAMES = {
    "credentials",
    "id_dsa",
    "id_ed25519",
    "id_rsa",
    "known_hosts",
    "hosts.yml",
    "secrets.json",
}


class BridgeError(Exception):
    pass


def configured_roots() -> list[Path]:
    raw_roots = os.environ.get("TERMUX_BRIDGE_ROOTS", "")
    if not raw_roots:
        raise BridgeError(
            "Set TERMUX_BRIDGE_ROOTS to one or more workspace directories first."
        )

    roots: list[Path] = []
    for raw_root in raw_roots.split(os.pathsep):
        if not raw_root:
            continue
        root = Path(raw_root).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise BridgeError(f"Allowed root is not a directory: {root}")
        if root not in roots:
            roots.append(root)
    if not roots:
        raise BridgeError("No valid workspace roots are configured.")
    return roots


def get_root(roots: list[Path], root_id: Any) -> Path:
    if not isinstance(root_id, str) or not root_id.isdigit():
        raise BridgeError("root_id must be a numeric ID returned by list_allowed_roots.")
    index = int(root_id)
    if index >= len(roots):
        raise BridgeError("Unknown root_id.")
    return roots[index]


def resolve_path(root: Path, relative_path: Any) -> Path:
    if not isinstance(relative_path, str) or not relative_path:
        raise BridgeError("relative_path must be a non-empty relative path.")
    candidate_path = Path(relative_path)
    if candidate_path.is_absolute() or any(part == ".." for part in candidate_path.parts):
        raise BridgeError("Path must remain inside the configured workspace.")
    if any(part.startswith(".") for part in candidate_path.parts if part not in ("", ".")):
        raise BridgeError("Hidden files and directories are not exposed.")

    try:
        resolved = (root / candidate_path).resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError) as exc:
        raise BridgeError("Path does not exist inside the configured workspace.") from exc
    return resolved


def list_directory(root: Path, relative_path: Any) -> str:
    directory = resolve_path(root, relative_path)
    if not directory.is_dir():
        raise BridgeError("The requested path is not a directory.")

    entries: list[str] = []
    try:
        for entry in sorted(directory.iterdir(), key=lambda item: item.name.casefold()):
            if entry.name.startswith(".") or entry.is_symlink():
                continue
            try:
                resolved = entry.resolve(strict=True)
                resolved.relative_to(root)
            except (OSError, ValueError):
                continue
            if resolved.is_dir():
                entries.append(f"DIR  {entry.name}/")
            elif resolved.is_file():
                entries.append(f"FILE {entry.name} ({resolved.stat().st_size} bytes)")
            if len(entries) >= MAX_DIRECTORY_ENTRIES:
                entries.append(f"... truncated at {MAX_DIRECTORY_ENTRIES} entries")
                break
    except OSError as exc:
        raise BridgeError(f"Could not list directory: {exc}") from exc
    return "\n".join(entries) if entries else "(empty)"


def read_text_file(root: Path, relative_path: Any) -> str:
    file_path = resolve_path(root, relative_path)
    if not file_path.is_file():
        raise BridgeError("The requested path is not a regular file.")
    if file_path.name.casefold() in BLOCKED_NAMES or file_path.suffix.lower() == ".env":
        raise BridgeError("This file type is blocked because it may contain credentials.")
    if file_path.suffix.lower() not in TEXT_SUFFIXES:
        raise BridgeError("Only approved text/code file extensions can be read.")
    try:
        if file_path.stat().st_size > MAX_FILE_BYTES:
            raise BridgeError(f"File exceeds the {MAX_FILE_BYTES}-byte read limit.")
        return file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise BridgeError("File is not valid UTF-8 text.") from exc
    except OSError as exc:
        raise BridgeError(f"Could not read file: {exc}") from exc


def git_status(root: Path, relative_path: Any) -> str:
    directory = resolve_path(root, relative_path)
    if not directory.is_dir():
        raise BridgeError("The requested path is not a directory.")
    try:
        result = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "-C",
                str(directory),
                "status",
                "--short",
                "--branch",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BridgeError(f"Could not run read-only git status: {exc}") from exc
    if result.returncode:
        message = result.stderr.strip() or "Not a Git repository."
        raise BridgeError(message)
    return result.stdout.strip() or "(clean; no changes)"


def github_repositories() -> str:
    try:
        result = subprocess.run(
            [
                "gh",
                "repo",
                "list",
                "--limit",
                "20",
                "--json",
                "nameWithOwner,description,isPrivate,url",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BridgeError(f"Could not run read-only gh repo list: {exc}") from exc
    if result.returncode:
        raise BridgeError(result.stderr.strip() or "gh repo list failed.")
    try:
        repositories = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise BridgeError("gh returned invalid JSON.") from exc
    return json.dumps(repositories, ensure_ascii=False, indent=2)


TOOLS = [
    {
        "name": "list_allowed_roots",
        "description": "Show the workspace directories explicitly allowed by the Termux owner.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_directory",
        "description": "List files and folders in an allowed workspace. Hidden files and symlinks are omitted.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root_id": {"type": "string", "description": "Numeric root ID from list_allowed_roots."},
                "relative_path": {"type": "string", "description": "Path relative to that root; use '.' for its top level."},
            },
            "required": ["root_id", "relative_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_text_file",
        "description": "Read an approved UTF-8 text/code file in an allowed workspace; credentials and hidden paths are blocked.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root_id": {"type": "string"},
                "relative_path": {"type": "string"},
            },
            "required": ["root_id", "relative_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "git_status",
        "description": "Run the fixed, read-only 'git status --short --branch' command in an allowed workspace directory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root_id": {"type": "string"},
                "relative_path": {"type": "string", "description": "Directory relative to the root; use '.' for its top level."},
            },
            "required": ["root_id", "relative_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "github_repositories",
        "description": "List up to 20 repositories visible to the Termux user's existing gh login; does not expose credentials.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def text_result(text: str, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


def call_tool(roots: list[Path], name: Any, arguments: Any) -> dict[str, Any]:
    if not isinstance(name, str) or not isinstance(arguments, dict):
        return text_result("Invalid tool call.", True)
    try:
        if name == "list_allowed_roots":
            return text_result("\n".join(f"{i}: {root}" for i, root in enumerate(roots)))
        if name == "github_repositories":
            return text_result(github_repositories())
        root = get_root(roots, arguments.get("root_id"))
        relative_path = arguments.get("relative_path")
        if name == "list_directory":
            return text_result(list_directory(root, relative_path))
        if name == "read_text_file":
            return text_result(read_text_file(root, relative_path))
        if name == "git_status":
            return text_result(git_status(root, relative_path))
        return text_result(f"Unknown tool: {name}", True)
    except BridgeError as exc:
        return text_result(str(exc), True)


def response(message_id: Any, result: Any = None, error: Any = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": message_id}
    if error is not None:
        payload["error"] = error
    else:
        payload["result"] = result
    return payload


def handle_message(message: Any, roots: list[Path]) -> dict[str, Any] | None:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return None
    method = message.get("method")
    if not isinstance(method, str):
        return None
    if "id" not in message:
        return None
    message_id = message["id"]

    if method == "initialize":
        return response(
            message_id,
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "termux-github-control", "version": "0.1.0"},
            },
        )
    if method == "ping":
        return response(message_id, {})
    if method == "tools/list":
        return response(message_id, {"tools": TOOLS})
    if method == "tools/call":
        params = message.get("params", {})
        if not isinstance(params, dict):
            return response(message_id, error={"code": -32602, "message": "Invalid params"})
        return response(
            message_id,
            call_tool(roots, params.get("name"), params.get("arguments", {})),
        )
    return response(message_id, error={"code": -32601, "message": "Method not found"})


def main() -> int:
    try:
        roots = configured_roots()
    except (BridgeError, OSError) as exc:
        print(f"termux-github-control: {exc}", file=sys.stderr)
        return 1

    for line in sys.stdin.buffer:
        if len(line) > MAX_LINE_BYTES:
            print(
                json.dumps(response(None, error={"code": -32600, "message": "Request too large"})),
                flush=True,
            )
            continue
        try:
            message = json.loads(line)
            result = handle_message(message, roots)
            if result is not None:
                print(json.dumps(result, ensure_ascii=False), flush=True)
        except (json.JSONDecodeError, UnicodeDecodeError):
            print(
                json.dumps(response(None, error={"code": -32700, "message": "Parse error"})),
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
