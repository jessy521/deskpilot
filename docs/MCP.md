# MCP servers

Lapwing can use tools from any [MCP](https://modelcontextprotocol.io) server, the same servers other MCP
clients use (calendar, notes, GitHub, databases, browsers…). Their tools show up to the agent as
`<server>__<tool>`; you don't write any code.

## Add a server

```bash
# a local server (started by the agent as a subprocess)
lapwing mcp add files -- npx -y @modelcontextprotocol/server-filesystem ~/Documents

# a remote server (Streamable HTTP), with a token kept in the keychain
lapwing mcp secret github_token
lapwing mcp add github --url https://api.githubcopilot.com/mcp/ --header "Authorization=keychain:github_token"

lapwing mcp list            # connects to each server and lists its tools
lapwing mcp remove files
```

`add` saves the server in `~/.deskpilot/config.yaml` and checks that it connects. Restart the agent
(`lapwing run`, or quit and reopen the app) to load changes.

The config entry looks like this, so entries from other MCP clients' `mcpServers` copy over directly:

```yaml
mcp_servers:
  files:
    command: npx
    args: ["-y", "@modelcontextprotocol/server-filesystem", "/Users/me/Documents"]
    env: {}                 # values may be "keychain:NAME"
  github:
    url: https://api.githubcopilot.com/mcp/
    headers: {Authorization: "keychain:github_token"}
    approve: once           # once | always | never
    enabled: true
```

## Approvals

| Tool | `approve: once` (default) | `always` | `never` |
|---|---|---|---|
| marked read-only by the server | runs without asking | asks | runs |
| other tools | asks once per server per task | asks | runs |
| marked destructive by the server | asks every time | asks | runs |

Use `never` only for servers you fully trust: the agent can then use every tool on it without asking.

## Notes

- Local servers start with a clean environment (PATH, HOME and a few basics) plus the `env` you set, so
  your other secrets aren't passed to them.
- Everything a server returns is treated as untrusted data, like web pages and files.
- If a server fails to start, the agent runs without it; the reason is in the agent's log and in
  `lapwing mcp list`. A server that crashes later is not restarted until the agent restarts.
