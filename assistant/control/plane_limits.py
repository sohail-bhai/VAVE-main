"""How long things last in the control plane: credentials, grants, silence.

Policy numbers rather than behaviour - the life of a token, how long a
task-scoped grant runs, and when a quiet agent or device counts as gone.
"""

# An agent credential lasts a month unless `agent_token_ttl_seconds` says
# otherwise, the same shape as a paired device's token. A remote helper that
# disappears without being revoked leaves no usable credential behind.
AGENT_TOKEN_TTL_SECONDS = 30 * 86400

# How long task-scoped access lasts unless the caller says otherwise.
DEFAULT_PERMISSION_SECONDS = 30 * 60

# An agent that has sent heartbeats and then goes quiet for this long is
# treated as gone. Silence from an agent that never sent one proves nothing.
AGENT_STALE_SECONDS = 90

# Devices report less often than agents; a phone is asleep most of the day.
DEVICE_STALE_SECONDS = 5 * 60
