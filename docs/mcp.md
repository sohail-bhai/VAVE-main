# Driving VAVE from another agent (MCP)

VAVE's tools speak the Model Context Protocol, so Claude Desktop, Cursor or any
MCP client can call them. That means the caller is a model with no dashboard and
no voice confirmation, which is why the server is narrow by design.

## Run it

```bash
python -m assistant.mcp_server            # stdio server
python -m assistant.mcp_server --list     # what a client would see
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
(`assistant/tool_schemas.py`), so a tool added for voice is available over MCP
with no second list to maintain.

## Safety

- Every call goes through `assistant/guard.py` — the same policy, confirmation
  and audit path as voice and the dashboard. A refusal is returned as text.
- Tools whose capability is **high** or **critical** (shell commands, file
  deletion, sending mail, merging code) are refused unless the operator starts
  the server with `--allow-risky`.
- An unknown tool, bad arguments or a tool that raises becomes an error result;
  the server keeps serving.

## Limits

- Tools only, no resources or prompts.
- stdio only: no HTTP transport, so a remote client needs an SSH/tunnel wrapper.
- A confirmation that needs a person still needs one: the guard will hold or
  refuse rather than let the external model approve for you.
