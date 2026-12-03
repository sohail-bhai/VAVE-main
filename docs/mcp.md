# Driving VAVE from another agent (MCP)

VAVE's tools speak the Model Context Protocol, so Claude Desktop, Cursor or any
MCP client can call them. That means the caller is a model with no dashboard and
no voice confirmation, which is why the server is narrow by design.

## Run it

```bash
python -m assistant.mcp_server            # stdio server
python -m assistant.mcp_server --list     # what a client would see
python -m assistant.mcp_server --allow-tools "browser_*,read_notes" --max-calls 50
```

Claude Desktop, in `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "vave": {
      "command": "D:/F drive Backup/sohail/jarvis/JarvisAssistant_V1_2_Config/venv/Scripts/python.exe",
      "args": ["-m", "assistant.mcp_server"]
    }
  }
}
```

Use the venv interpreter: the app's dependencies are installed there, not in a
global Python.

## What it exposes

`tools/list` comes from the same schema the local brain sees
(`assistant/tool_schemas/`, one module per domain), so a tool added for voice is
available over MCP with no second list to maintain.

## Safety

- Every call goes through `assistant/guard.py` — the same policy, confirmation
  and audit path as voice and the dashboard. A refusal is returned as text.
- Tools whose capability is **high** or **critical** (shell commands, file
  deletion, sending mail, merging code) are refused unless the operator starts
  the server with `--allow-risky`.

`--allow-risky` answers *how dangerous*. Two more flags answer *how much and
which*, because a research client has no business calling `write_file` and a
model in a loop should not run unattended forever:

- `--allow-tools` takes comma-separated `fnmatch` patterns (`browser_*`,
  `read_notes`). Omitted means every tool the risk rule allows.
- `--max-calls` caps tool calls for the session (default 100, 0 disables).

Both are checked before a tool runs, so a refusal costs no work and is not
counted against the budget. `tools/list` is not a tool call.
- An unknown tool, bad arguments or a tool that raises becomes an error result;
  the server keeps serving.

## Limits

- Tools only, no resources or prompts.
- stdio only: no HTTP transport, so a remote client needs an SSH/tunnel wrapper.
- A confirmation that needs a person still needs one: the guard will hold or
  refuse rather than let the external model approve for you.
