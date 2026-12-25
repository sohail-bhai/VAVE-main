"""Building and checking software - tool schemas.

Scaffolding, whole coding projects, project ideas and git.
"""

CODING_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_coding_workflow",
            "description": "Executes a full coding workflow: Planner creates a file-level plan, parallel Coder agents implement tasks in dependency waves, tests run automatically, a Verifier reviews the evidence, and a Fixer iterates until tests pass. Returns a report with every agent's output.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "The coding goal (e.g. 'add user authentication to the Flask app', 'refactor the API layer', 'fix failing tests in test_auth.py')."},
                    "project_path": {"type": "string", "description": "Path to the project root (default: current directory)."},
                    "max_cycles": {"type": "integer", "description": "Maximum Plan-Code-Test-Fix cycles (default 3)."},
                    "test_command": {"type": "string", "description": "Optional test command. Auto-detected when omitted."},
                    "commit": {"type": "boolean", "description": "Commit the changes when the workflow succeeds (default false)."}
                },
                "required": ["goal"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "manage_coding_project",
            "description": "Smart AI Project Manager mode. Takes a project goal, synthesizes a Vision Specification with strict acceptance criteria and automated test commands, divides work across OpenCode CLI, ALINA Swarm, and OpenClaw, evaluates outputs, and loops critique remarks back until approved.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "The high-level project goal or feature specification."},
                    "project_path": {"type": "string", "description": "Path to the project root directory (default: current directory)."},
                    "max_loops": {"type": "integer", "description": "Maximum Manager critique and loopback cycles (default 3)."}
                },
                "required": ["goal"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "scaffold_code",
            "description": "Generates code based on a prompt and writes it to a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Description of the code or module to scaffold"},
                    "filename": {"type": "string", "description": "Target filename to save the generated code"}
                },
                "required": ["prompt", "filename"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "deep_test_project",
            "description": "Boots project dev server, launches browser, takes vision screenshots, and generates a QA report.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_command": {"type": "string", "description": "Command to boot the project, e.g. 'npm run dev'"},
                    "url": {"type": "string", "description": "URL to inspect, e.g. 'http://localhost:3000'"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "scrape_project_ideas",
            "description": "Analyzes project repository context and suggests high-impact open source references and ideas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_path": {"type": "string", "description": "Path to project root directory (default '.')"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "git_auto_commit_and_push",
            "description": "Commits the named paths with an AI-generated commit message. Only the paths you name are committed - if the user did not say which files, ask them instead of guessing. A push always asks the user first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "paths": {"type": "array", "items": {"type": "string"}, "description": "The changed files or directories to commit, by path."},
                    "push": {"type": "boolean", "description": "Whether to offer git push after committing (the user is always asked first; default False)"}
                },
                "required": ["paths"]
            }
        }
    },
]
