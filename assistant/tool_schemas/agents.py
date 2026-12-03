"""Handing work to other agents - tool schemas.

Delegation: parallel agents, the swarm, and the coding engines.
"""

AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "spawn_parallel_agents",
            "description": "Dynamically spawns multiple sub-agents to execute tasks in parallel.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_list": {
                        "type": "string",
                        "description": "A string representation of a Python list of dicts. Example: \"[ {'role': 'Coder', 'task': 'write a python script'}, {'role': 'Researcher', 'task': 'find python docs'} ]\""
                    }
                },
                "required": ["task_list"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_actor_critic_research",
            "description": "Triggers the Deep Web Researcher Swarm. It spawns an Actor agent to browse and research, and a Critic agent to review the draft, refining it iteratively.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "The complex topic to research deeply."}
                },
                "required": ["topic"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_swarm_dag",
            "description": "Runs a multi-stage goal as a dependency graph of sub-agent roles (Researcher, Planner, Coder, Verifier). Each node runs after its dependencies finish and sees their outputs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "nodes": {"type": "string", "description": "JSON list of node dicts. Example: \"[ {'id': 'fetch', 'role': 'Researcher', 'task': 'gather facts', 'needs': []}, {'id': 'write', 'role': 'Coder', 'task': 'write it', 'needs': ['fetch']} ]\""}
                },
                "required": ["nodes"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_actor_critic",
            "description": "A generator role drafts an answer and a critic role judges it against the goal and safety rules, refining until approval or the cap.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "The goal to achieve."},
                    "actor_role": {"type": "string", "description": "Generator role (default Coder)."},
                    "critic_role": {"type": "string", "description": "Judge role (default Verifier)."},
                    "max_iterations": {"type": "integer", "description": "Critic rounds before giving up (default 3)."}
                },
                "required": ["goal"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ask_openclaw",
            "description": (
                "Hands a task to the installed OpenClaw agent worker and "
                "returns its reply. Use it only when the user names OpenClaw, "
                "or asks for a second agent or a long background job."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task": {"type": "string",
                             "description": "The whole task, in plain language"},
                    "model": {"type": "string",
                              "description": "Optional model override, e.g. 'ollama/qwen2.5:3b'"},
                    "background": {
                        "type": "boolean",
                        "description": ("True for a long job: the run continues on "
                                        "its own and its result is written to "
                                        "the task journal instead of waiting here.")
                    }
                },
                "required": ["task"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_openclaw_command",
            "description": "Runs a command on the local OpenClaw / MoltbotDen agent gateway.",
            "parameters": {
                "type": "object",
                "properties": {
                    "subcommand": {"type": "string", "description": "Subcommand to run (e.g. 'status', 'ping', 'agents')."},
                    "args": {"type": "string", "description": "Optional command arguments string."}
                },
                "required": ["subcommand"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_opencode_task",
            "description": "Delegates a full software development, refactoring, or scaffolding task to the local OpenCode desktop CLI.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "The coding task instruction."},
                    "directory": {"type": "string", "description": "Working directory (default: current directory)."},
                    "model": {"type": "string", "description": "Optional model override."}
                },
                "required": ["prompt"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_opencode_models",
            "description": "Lists all AI models available to the local OpenCode engine.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_coding_agents",
            "description": "Lists every registered coding agent role and coding app the workflow can distribute work to.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "coding_workflow_stats",
            "description": "Shows coding workflow history: runs, successes, and the most common recorded failure reasons.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
]
