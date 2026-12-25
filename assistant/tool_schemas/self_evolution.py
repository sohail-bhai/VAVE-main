"""Self-evolution - tool schemas.

Recording capability gaps and, with approval, closing them.
"""

SELF_EVOLUTION_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "propose_new_feature",
            "description": "Adds a missing feature or tool to the project's developer roadmap (docs/plan.md). Call this when the user asks you to do something you cannot currently do.",
            "parameters": {
                "type": "object",
                "properties": {
                    "feature_name": {"type": "string", "description": "Short name for the feature"},
                    "description": {"type": "string", "description": "Brief description of what the user wanted you to do"}
                },
                "required": ["feature_name", "description"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "record_capability_gap",
            "description": "Logs an unsupported task, missing tool, or failed action as a capability gap for End-of-Day review and autonomous self-evolution.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_description": {"type": "string", "description": "The user request or task that could not be completed reliably."},
                    "missing_capability": {"type": "string", "description": "Concise title of the missing tool or feature (e.g. 'Telegram File Uploader', 'Docker Container Manager')."},
                    "reason": {"type": "string", "description": "Why current tools failed or were insufficient."},
                    "proposed_solution": {"type": "string", "description": "Technical design or blueprint for how ALINA should implement this capability."}
                },
                "required": ["task_description", "missing_capability", "reason", "proposed_solution"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_capability_gaps",
            "description": "Lists logged capability gaps pending user approval or review.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "description": "Filter by status: 'pending', 'approved', 'implemented', 'failed', or 'all' (default: 'pending')."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "approve_and_implement_gap",
            "description": "Implements and verifies a capability gap that the user already approved in the GUI or Telegram. Never approves a pending gap.",
            "parameters": {
                "type": "object",
                "properties": {
                    "gap_id": {"type": "string", "description": "The unique ID of the capability gap to implement."}
                },
                "required": ["gap_id"]
            }
        }
    },
]
