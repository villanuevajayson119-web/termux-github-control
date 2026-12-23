# Termux setup

This is a local, read-only MCP server for an MCP client that can launch stdio
servers on the same device. It does not open a network port or provide an
unrestricted shell.

## Install in Termux

```sh
pkg update
pkg install git python gh
gh auth status
gh auth setup-git
git clone https://github.com/villanuevajayson119-web/termux-github-control.git
```

Choose a workspace to expose. Start narrowly; do not use the whole home
directory if it contains private files.

```sh
mkdir -p "$HOME/projects"
cd "$HOME/termux-github-control"
TERMUX_BRIDGE_ROOTS="$HOME/projects" python bridge.py
```

The last command waits for MCP JSON-RPC messages on stdin/stdout. Stop it with
Ctrl+C. It is a protocol server, not an interactive shell.

## Connect an MCP client

In an MCP client that supports local stdio servers, add a server with:

- Command: `python`
- Arguments: `/data/data/com.termux/files/home/termux-github-control/bridge.py`
- Environment: `TERMUX_BRIDGE_ROOTS=/data/data/com.termux/files/home/projects`

Use the actual Termux home path if it differs. The client must be able to
launch processes inside Termux. Merely logging into GitHub or running this
server in a separate terminal does not attach it to a chat.

This Copilot chat session cannot register custom MCP servers dynamically.
The bridge will only appear in a client/session where an administrator or
client configuration has explicitly enabled that MCP server.

## Available read-only tools

- `list_allowed_roots`: show configured workspace roots.
- `list_directory`: list a directory under an allowed root.
- `read_text_file`: read selected UTF-8 code/text files up to 200 KB.
- `git_status`: run the fixed command `git status --short --branch`.
- `github_repositories`: show up to 20 repositories from the existing `gh` login.

The bridge rejects absolute paths, traversal, hidden paths, symlink escapes,
credential-like files and unapproved extensions. It has no write-file,
arbitrary-command, `git push`, or network-listener tool. GitHub operations
reuse the existing `gh` login; tokens are never returned by a tool.

Run local checks with:

```sh
python -m unittest -v
```
