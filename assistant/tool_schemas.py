"""The JSON schemas VAVE offers the model - data, not logic.

Split out of tool_registry (roadmap R4.4): the registry keeps tool
selection and the function table; the schema the model is given lives
here. tool_registry re-exports LLM_TOOLS and WEB_TOOLS, so ai_brain,
agent_loop and every other caller are unchanged. Nothing here imports
the registry: a schema is pure data.
"""

def _tool(name, description, properties, required=None):
    """Shorthand for one entry in the schema the model is given."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties,
                           "required": required or []},
        },
    }

# Browsing and GitLab. These are written out with the same shape as the rest,
# just built by a helper because there are a lot of them.
WEB_TOOLS = [
    _tool("browse", "Open a web page in the real browser and read what is on it. "
          "Use this whenever the user names a website or asks you to look something "
          "up on a specific site.",
          {"url": {"type": "string", "description": "The address to open."}},
          ["url"]),
    _tool("browser_read", "Read the page that is currently open again, without "
          "clicking anything. Use `full` when you need the whole page.",
          {"full": {"type": "boolean", "description": "Read the long version."}}),
    _tool("browser_elements", "List everything on the current page that can be "
          "clicked or typed into, numbered. Use this when you are not sure what to "
          "click next.", {}),
    _tool("browser_click", "Click something on the page, by its number from "
          "browser_elements or by the words shown on it.",
          {"target": {"type": "string", "description": "A number, or the visible text."}},
          ["target"]),
    _tool("browser_type", "Type into a box on the page. Set submit to true to press "
          "Enter afterwards, which is how you send a search or a chat message.",
          {"target": {"type": "string", "description": "A number, or the box's label."},
           "text": {"type": "string", "description": "What to type."},
           "submit": {"type": "boolean", "description": "Press Enter after typing."}},
          ["target", "text"]),
    _tool("browser_press", "Press a single key, such as Enter or Escape.",
          {"key": {"type": "string"}}, ["key"]),
    _tool("browser_wait_for", "Wait until some text appears on the page. Use this "
          "when a site is still loading or still writing an answer.",
          {"text": {"type": "string"}, "seconds": {"type": "number"}}, ["text"]),
    _tool("browser_screenshot", "Save a picture of the page, for when the text is "
          "not enough to tell what is going on.", {}),
    _tool("browser_ask_site", "Open a site that has a chat or search box, ask it "
          "one question, wait for the answer, and bring the answer back. Use this "
          "for 'ask ChatGPT ...', 'ask Perplexity ...' and the like.",
          {"url": {"type": "string", "description": "e.g. https://chatgpt.com"},
           "prompt": {"type": "string", "description": "The question to ask."},
           "answer_appears_within": {"type": "number",
                                     "description": "Seconds to wait. Default 90."}},
          ["url", "prompt"]),

    _tool("browser_fill_form", "Fill several boxes on the page at once. Send an "
          "object of label or number to value.",
          {"fields": {"type": "object", "description": '{"Email": "me@x.com"}'}},
          ["fields"]),
    _tool("browser_tabs", "List the open browser tabs.", {}),
    _tool("browser_new_tab", "Open another tab, so a side trip does not lose the "
          "page you were on.", {"url": {"type": "string"}}),
    _tool("browser_switch_tab", "Go back to a tab by its number.",
          {"index": {"type": "number"}}, ["index"]),
    _tool("browser_wait_for_login", "When a site asks for a sign-in, call this and "
          "wait. The user signs in themselves in the window. NEVER type a password.",
          {"seconds": {"type": "number", "description": "How long to wait. Default 180."}}),
    _tool("remember_about_site", "Write down something you worked out about a site "
          "- where a page lives, which element is the search box, that it needs a "
          "login - so the next visit is faster.",
          {"url": {"type": "string"}, "note": {"type": "string"}},
          ["url", "note"]),

    _tool("web_api_get", "Read from any service's API. Use this instead of the "
          "browser whenever the service has an API - the answer is exact and it "
          "either worked or it did not. Name a stored credential with auth_secret; "
          "you never handle the value.",
          {"url": {"type": "string", "description": "Full https:// address."},
           "params": {"type": "object", "description": "Query parameters."},
           "auth_secret": {"type": "string",
                           "description": "Name of a stored credential, e.g. github_token."},
           "auth_style": {"type": "string",
                          "description": "bearer, token, private-token, x-api-key or basic."}},
          ["url"]),
    _tool("web_api_call", "Change something through a service's API: POST, PUT, "
          "PATCH or DELETE. Same credential handling as web_api_get.",
          {"method": {"type": "string"}, "url": {"type": "string"},
           "body": {"type": "object", "description": "JSON body to send."},
           "params": {"type": "object"},
           "auth_secret": {"type": "string"}, "auth_style": {"type": "string"}},
          ["method", "url"]),

    _tool("shared_folders", "Say which folders on this computer are reachable "
          "from the user's phone.", {}),
    _tool("list_shared_files", "List what is in a shared folder on this computer.",
          {"path": {"type": "string", "description": "Folder. Empty means the first share."}}),
    _tool("find_shared_file", "Find a file by name in the shared folders, for "
          "'where did I put my ...' questions.",
          {"query": {"type": "string"}}, ["query"]),

    _tool("gitlab_list_issues", "List issues on a GitLab project, so you can pick "
          "one to work on. The project looks like 'group/repository'.",
          {"project": {"type": "string"}, "state": {"type": "string"},
           "limit": {"type": "number"}}, ["project"]),
    _tool("gitlab_read_issue", "Read one GitLab issue in full, with its comments, "
          "to understand what is actually being asked for.",
          {"project": {"type": "string"}, "issue_iid": {"type": "number"}},
          ["project", "issue_iid"]),
    _tool("gitlab_find_file", "Search a GitLab repository for the file an issue is "
          "about, before trying to change anything.",
          {"project": {"type": "string"}, "query": {"type": "string"}},
          ["project", "query"]),
    _tool("gitlab_read_file", "Read a file from a GitLab repository, so your fix is "
          "written against the real code rather than a guess.",
          {"project": {"type": "string"}, "path": {"type": "string"},
           "ref": {"type": "string", "description": "Branch. Defaults to the main one."}},
          ["project", "path"]),
    _tool("gitlab_propose_fix", "Put a fix on its own branch and open a merge "
          "request. Send the complete new contents of the file, not a patch. This "
          "does not merge anything.",
          {"project": {"type": "string"}, "issue_iid": {"type": "number"},
           "path": {"type": "string"},
           "new_content": {"type": "string",
                           "description": "The whole file, after your fix."},
           "summary": {"type": "string", "description": "One line on what changed."}},
          ["project", "issue_iid", "path", "new_content"]),
    _tool("gitlab_merge", "Merge a merge request. Only do this when the user has "
          "asked for it - it changes the real repository.",
          {"project": {"type": "string"}, "merge_request_iid": {"type": "number"}},
          ["project", "merge_request_iid"]),

    _tool("github_list_issues", "List issues on a GitHub repository, so you can pick "
          "one to work on. The repo looks like 'owner/repository'.",
          {"repo": {"type": "string"}, "state": {"type": "string"},
           "limit": {"type": "number"}}, ["repo"]),
    _tool("github_read_issue", "Read one GitHub issue in full, with its comments, "
          "to understand what is actually being asked for.",
          {"repo": {"type": "string"}, "issue_number": {"type": "number"}},
          ["repo", "issue_number"]),
    _tool("github_find_file", "Search a GitHub repository for the file an issue is "
          "about, before trying to change anything.",
          {"repo": {"type": "string"}, "query": {"type": "string"}},
          ["repo", "query"]),
    _tool("github_read_file", "Read a file from a GitHub repository, so your fix is "
          "written against the real code rather than a guess.",
          {"repo": {"type": "string"}, "path": {"type": "string"},
           "ref": {"type": "string", "description": "Branch or commit. Defaults to default branch."}},
          ["repo", "path"]),
    _tool("github_propose_fix", "Put a fix on its own branch and open a pull "
          "request. Send the complete new contents of the file. This "
          "does not merge anything.",
          {"repo": {"type": "string"}, "issue_number": {"type": "number"},
           "path": {"type": "string"},
           "new_content": {"type": "string",
                           "description": "The whole file, after your fix."},
           "summary": {"type": "string", "description": "One line on what changed."}},
          ["repo", "issue_number", "path", "new_content"]),

    _tool("list_home_devices", "List the smart home devices and their current "
          "states, from Home Assistant. Optionally narrow to one domain such "
          "as 'light' or 'climate'.",
          {"domain": {"type": "string",
                      "description": "Optional domain filter, e.g. 'light'."}},
          []),
    _tool("get_device_state", "Read the current state of one smart home "
          "device, e.g. 'light.bedroom'.",
          {"entity_id": {"type": "string",
                         "description": "The device, e.g. 'light.bedroom'."}},
          ["entity_id"]),
    _tool("control_device", "Act on a smart home device and report the "
          "verified state afterwards. Actions: on, off, toggle, brightness "
          "(needs a 0-100 value, lights only), temperature (needs degrees, "
          "climate only).",
          {"entity_id": {"type": "string"},
           "action": {"type": "string",
                      "description": "on, off, toggle, brightness, temperature"},
           "value": {"description": "Number for brightness or temperature."}},
          ["entity_id", "action"]),
]


# The JSON schema describing our tools to the LLM
LLM_TOOLS = WEB_TOOLS + [
    {
        "type": "function",
        "function": {
            "name": "search_google_drive",
            "description": "Searches Google Drive for files, presentations, spreadsheets, or documents matching the query.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search term or filename to look for in Google Drive."},
                    "limit": {"type": "integer", "description": "Maximum number of files to return (default 5)."}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_google_drive_file",
            "description": "Retrieves the content or text excerpt of a specific file in Google Drive by its file ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_id": {"type": "string", "description": "The Google Drive file ID to read."}
                },
                "required": ["file_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "upload_google_drive_file",
            "description": "Uploads a new file or document to Google Drive.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The filename including extension (e.g. 'Project_Notes.txt')."},
                    "content": {"type": "string", "description": "The text content of the file."}
                },
                "required": ["name", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "sync_google_drive",
            "description": "Synchronizes Google Drive files with local semantic vector memory and purges deleted documents.",
            "parameters": {
                "type": "object",
                "properties": {
                    "full_reindex": {"type": "boolean", "description": "If true, forces re-chunking and re-indexing of all Drive files."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "semantic_search_google_drive",
            "description": "Performs deep semantic vector similarity search across indexed Google Drive document contents.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The natural language query or concept to search for."},
                    "limit": {"type": "integer", "description": "Maximum number of semantic excerpts to return (default 5)."}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "export_to_google_drive",
            "description": "Uploads a document or note to Google Drive and indexes it immediately into vector memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The destination filename on Google Drive."},
                    "content": {"type": "string", "description": "The document contents to write."},
                    "mime_type": {"type": "string", "description": "MIME type (default 'text/plain')."}
                },
                "required": ["name", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "summarize_gmail_inbox",
            "description": "Retrieves recent unread emails from Gmail and returns a clean executive summary.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Number of recent unread emails to inspect (default 5)."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "draft_gmail_message",
            "description": "Creates an email draft in Gmail without sending it immediately.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "Recipient email address."},
                    "subject": {"type": "string", "description": "Email subject line."},
                    "body": {"type": "string", "description": "Body text of the draft email."}
                },
                "required": ["to", "subject", "body"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_google_calendar_event",
            "description": "Schedules a new meeting or event on Google Calendar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "Title or summary of the meeting/event."},
                    "start_time_iso": {"type": "string", "description": "ISO 8601 start timestamp (e.g. '2026-09-04T18:00:00Z'). Defaults to 1 hour from now if omitted."},
                    "duration_minutes": {"type": "integer", "description": "Duration in minutes (default 60)."},
                    "description": {"type": "string", "description": "Optional notes or meeting agenda."}
                },
                "required": ["summary"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_google_doc",
            "description": "Creates a new Google Document with a title and optional initial content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Title of the Google Document."},
                    "content": {"type": "string", "description": "Initial text content to insert into the document."}
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_google_slides",
            "description": "Creates a Google Slides presentation from a title and an outline of slides.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Title of the presentation."},
                    "slides": {
                        "type": "array",
                        "description": "One entry per slide: a title string, or an object with a title and bullets.",
                        "items": {"type": "string"}
                    }
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "close_app",
            "description": "Closes or terminates a running desktop application by name (e.g. 'notepad', 'chrome', 'netflix', 'spotify', 'calculator').",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "The name of the application to close."
                    }
                },
                "required": ["app_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "send_telegram_update",
            "description": "Sends a message directly to the user's Telegram app. Useful for sending updates, reports, or asking questions when the user is away from their computer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message_text": {
                        "type": "string",
                        "description": "The message to send to the user on Telegram."
                    }
                },
                "required": ["message_text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "notify_user",
            "description": "Shows a desktop notification with a title and message text on this computer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "The notification title."
                    },
                    "message": {
                        "type": "string",
                        "description": "The notification body text."
                    }
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "send_telegram_screenshot",
            "description": "Takes a live screenshot of the desktop and sends it directly as a photo to the user's paired Telegram phone.",
            "parameters": {
                "type": "object",
                "properties": {
                    "caption": {
                        "type": "string",
                        "description": "Optional caption to send with the screenshot."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "start_overwatch",
            "description": "Start the AI Overwatch mode, which visually monitors the screen in a background thread and automatically clicks UI elements matching given rules.",
            "parameters": {
                "type": "object",
                "properties": {
                    "rules": {
                        "type": "array",
                        "description": "List of rule objects. E.g. [{\"target_text\": \"submit\", \"auto_click\": true, \"require_focus\": false, \"pattern\": \"exact\"}]",
                        "items": {
                            "type": "object",
                            "properties": {
                                "target_text": {"type": "string"},
                                "auto_click": {"type": "boolean"},
                                "require_focus": {"type": "boolean"},
                                "pattern": {"type": "string", "enum": ["exact", "contains"]}
                            }
                        }
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "stop_overwatch",
            "description": "Deactivates Overwatch Mode. VAVE will stop constantly scanning the screen in the background.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "disable_speech_output",
            "description": "Mutes VAVE's Text-to-Speech voice so he stops speaking out loud. He will only reply via text. Use this if the user wants quiet time.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "enable_speech_output",
            "description": "Unmutes VAVE's Text-to-Speech voice so he can speak out loud again.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "disable_voice_input",
            "description": "Temporarily turns off VAVE's microphone, stopping him from listening to the user's voice or wake words. Useful if the user wants quiet time or wants to type instead.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "enable_voice_input",
            "description": "Turns the microphone and wake word detection back on so VAVE can hear the user again.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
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
            "name": "scroll",
            "description": "Scrolls the mouse wheel up (positive) or down (negative).",
            "parameters": {
                "type": "object",
                "properties": {
                    "clicks": {"type": "integer", "description": "Number of clicks to scroll (e.g. 500 or -500)"}
                },
                "required": ["clicks"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "drag_and_drop",
            "description": "Drags the mouse from a start coordinate to an end coordinate.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_x": {"type": "integer"},
                    "start_y": {"type": "integer"},
                    "end_x": {"type": "integer"},
                    "end_y": {"type": "integer"}
                },
                "required": ["start_x", "start_y", "end_x", "end_y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_clipboard",
            "description": "Reads text from the system clipboard.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_clipboard",
            "description": "Writes text to the system clipboard.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to write to clipboard"}
                },
                "required": ["text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_terminal_command",
            "description": "Executes a background terminal/shell command and returns the output.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The command to run (e.g. 'ping google.com', 'npm install')"}
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "Lists files and folders in a given directory path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "The path to list (default is '.')"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Reads the contents of a local text file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to the file"}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analyse_file",
            "description": (
                "Measured structure of a text or Markdown file: size, line "
                "count, headings, and the longest/shortest sections. Use "
                "this instead of guessing which section is biggest."),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file"},
                    "top": {"type": "integer", "description": "How many sections to list (default 5)"}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Writes text content to a local file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to the file"},
                    "content": {"type": "string", "description": "Content to write"}
                },
                "required": ["path", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_spreadsheet",
            "description": (
                "Creates a real spreadsheet file (CSV, which Excel opens) from "
                "rows of data. Use this instead of typing into Excel: it is "
                "exact, verified, and leaves a file you can name."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Where to save it, e.g. 'budget.csv', 'data/report.xlsx' or 'data/report.csv'"},
                    "headers": {"type": "array", "items": {"type": "string"},
                                "description": "Optional column headings, e.g. ['Name','Score']"},
                    "rows": {"type": "array", "items": {"type": "array", "items": {}},
                             "description": "The data: a list of rows, each a list of cell values"}
                },
                "required": ["path", "rows"]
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
            "name": "get_clickable_elements",
            "description": "Scans a window and returns every clickable element with its label, kind and exact (x, y) coordinates for click_at. Defaults to the window in focus; pass window_title to inspect a different one. This is the most reliable way to see what is on screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "window_title": {"type": "string", "description": "Optional full or partial window title to scan instead of the focused window."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ingest_document",
            "description": "Reads a PDF or text file and saves it to the vector knowledge base.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute path to the document file"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ask_document",
            "description": "Searches the vector knowledge base to answer a question based on ingested documents.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The question to ask about the documents"}
                },
                "required": ["question"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "send_email",
            "description": "Sends an email to a recipient.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to_address": {"type": "string", "description": "The recipient's email address"},
                    "subject": {"type": "string", "description": "The subject of the email"},
                    "body": {"type": "string", "description": "The main text body of the email"}
                },
                "required": ["to_address", "subject", "body"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "provide_morning_briefing",
            "description": "Synthesizes the user's weather, schedule, and unread emails into a concise briefing.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_schedule",
            "description": "Retrieves upcoming events from the user's Google Calendar.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_meeting",
            "description": "Schedules an event on Google Calendar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "The title of the meeting"},
                    "time_str": {"type": "string", "description": "The start time in ISO 8601 format, e.g. 2024-05-15T10:00:00-07:00"}
                },
                "required": ["summary", "time_str"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Opens a desktop application on the computer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "The name of the app (e.g., chrome, notepad, calculator, vscode)"}
                },
                "required": ["app_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "tell_time",
            "description": "Speaks the current local time.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "tell_battery",
            "description": "Checks and speaks the current battery percentage and power status.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "set_volume",
            "description": "Sets the system volume to a specific level (0 to 100).",
            "parameters": {
                "type": "object",
                "properties": {
                    "level": {"type": "integer", "description": "Volume level from 0 to 100"}
                },
                "required": ["level"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_google",
            "description": "Searches Google for a given query in the web browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_youtube",
            "description": "Searches YouTube for a given query in the web browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Types text automatically using the keyboard. Pass window_title to ensure focus before typing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The text to type"},
                    "window_title": {"type": "string", "description": "Optional window title to focus before typing (e.g. 'Notepad')"}
                },
                "required": ["text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "press_key",
            "description": "Presses a keyboard key or shortcut. Accepts a single key ('enter', 'tab', 'esc') or a combination ('ctrl+s', 'ctrl+shift+n', 'alt+f4', 'win+r'). Use this for saving, copying, selecting all, closing, and opening the Run dialog.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "The key or combination, e.g. 'enter' or 'ctrl+s'"}
                },
                "required": ["key"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "press_hotkey",
            "description": "Presses a keyboard shortcut such as 'ctrl+s', 'ctrl+c', 'alt+tab' or 'win+r'. Modifiers are held down for the final key.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keys": {"type": "string", "description": "The shortcut, e.g. 'ctrl+shift+esc'"}
                },
                "required": ["keys"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "wait",
            "description": "Pauses for a moment so the interface can catch up. Use after opening an app or clicking something before reading the screen again.",
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {"type": "number", "description": "How long to wait, between 0 and 30 (default 1)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_windows",
            "description": "Lists the open application windows and marks which one is in focus. Use this first when a task involves a specific app so you can focus the right window.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "focus_window",
            "description": "Brings a window to the front by its title so that clicks and typing land in the right application.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Full or partial window title, e.g. 'Notepad' or 'Chrome'"}
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "close_window",
            "description": "Closes a window by title, or the window currently in focus when no title is given. This closes a window, unlike close_app which terminates the whole process.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Full or partial window title. Omit to close the window in focus."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "click_element",
            "description": "Clicks a button, menu item, link, tab or checkbox by its visible label. PREFER THIS over click_at: you name the button and VAVE finds it, so there are no coordinates to get wrong. Use the label exactly as get_clickable_elements printed it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The visible label of the element, e.g. 'Save', 'Rename', 'OK'"},
                    "window_title": {"type": "string", "description": "Optional: the window to look in. Defaults to the window in focus."}
                },
                "required": ["name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "choose_from_list",
            "description": (
                "Clicks the closest single match for a label when the screen "
                "shows many similar rows - a profile tile, a menu entry, a "
                "poster. Unlike click_element it does not ask which one when "
                "labels are close; it picks the best match and names it. "
                "Use it for chooser screens."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The label of the row to choose, e.g. 'Sohail'"},
                    "window_title": {"type": "string", "description": "Optional: the window to look in. Defaults to the window in focus."}
                },
                "required": ["name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "find_and_click_text",
            "description": "Finds visible text on screen and clicks it. Uses UI Automation first, screenshot OCR second, so text inside browsers, canvas apps and images works too. Pass window_title to scope the search to one window.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_text": {"type": "string", "description": "The text label to search for and click"},
                    "window_title": {"type": "string", "description": "Optional window to search inside (focused first; matches outside it are ignored)"}
                },
                "required": ["target_text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "click_at",
            "description": "Clicks at specific screen coordinates (x, y). Use this only when the target has no label - click_element is more reliable for anything named.",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "The X screen coordinate"},
                    "y": {"type": "integer", "description": "The Y screen coordinate"}
                },
                "required": ["x", "y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "double_click_at",
            "description": "Double-clicks at screen coordinates. Use to open a file or folder from a list, or to select a word.",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "The X screen coordinate"},
                    "y": {"type": "integer", "description": "The Y screen coordinate"}
                },
                "required": ["x", "y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "right_click_at",
            "description": "Right-clicks at screen coordinates to open a context menu. Follow with get_clickable_elements to read the menu items.",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "The X screen coordinate"},
                    "y": {"type": "integer", "description": "The Y screen coordinate"}
                },
                "required": ["x", "y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "move_mouse",
            "description": "Moves the mouse pointer without clicking, to reveal a hover menu or tooltip.",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "The X screen coordinate"},
                    "y": {"type": "integer", "description": "The Y screen coordinate"}
                },
                "required": ["x", "y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "take_screenshot",
            "description": "Captures a screenshot and returns both the file path and a Vision AI analysis of what is on screen (windows, text, UI elements).",
            "parameters": {
                "type": "object",
                "properties": {
                    "analyze": {"type": "boolean", "description": "Also describe the shot with Vision AI (default true; pass false for a fast path-only capture)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": "Opens a website URL in the user's default browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "The website URL or name to open"}
                },
                "required": ["url"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Saves a fact, user preference, or piece of context to permanent memory so you can recall it in the future.",
            "parameters": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "description": "The explicit fact to remember (e.g. 'The user's favorite color is blue')"}
                },
                "required": ["fact"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "recall_memories",
            "description": "Reads back what is in permanent memory. Use for 'what do you remember' or 'what do you know about my sister' - never to SAVE anything.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Optional topic to search for (e.g. 'birthday'). Empty lists the newest facts."}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Searches the internet for information, news, or answers and returns a summary of the top results. Use this when you need real-time or factual knowledge.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query (e.g., 'who won the super bowl 2024')"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_unread_emails",
            "description": "Reads the user's latest unread emails from Gmail.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Number of emails to read (default 5)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Gets the live weather and temperature for a given city.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "The city name"}
                },
                "required": ["city"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "update_setting",
            "description": "Dynamically change VAVE settings (like voice speed/volume).",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "The setting key, e.g. 'voice_rate' (speed) or 'voice_volume'."},
                    "value": {"type": "number", "description": "The new value (e.g. 150 for rate, or 0.5 for volume)."}
                },
                "required": ["key", "value"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_screen",
            "description": "Reads all visible text or a specific line from the active window or screen (such as Notepad, Word, browser, code editor). Use this when the user asks to read, inspect, or get content or lines from an open application or screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "line_number": {
                        "type": "integer",
                        "description": "Optional 1-indexed line number to read (e.g. 2 for 2nd line, 10 for 10th line). If omitted, reads all text."
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_to_screen_line",
            "description": "Writes, adds, or appends text onto a specific line in an open document or editor window (such as Notepad, Word, or code editor).",
            "parameters": {
                "type": "object",
                "properties": {
                    "line_number": {
                        "type": "integer",
                        "description": "The 1-indexed line number to write or append text to."
                    },
                    "text": {
                        "type": "string",
                        "description": "The text to write or add onto the line."
                    }
                },
                "required": ["line_number", "text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_screen",
            "description": "Uses a local Vision AI to look at a screenshot and answer a question about the screen. Use this when the user asks 'what am I looking at', 'describe the image', or asks about visual layout (not just text).",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "The question to ask the Vision AI about the screen (e.g. 'What is on the screen?', 'What game is the user playing?')"}
                },
                "required": ["prompt"]
            }
        }
    },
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
    {"type": "function", "function": {"name": "tell_date", "description": "Speaks the current date.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "mute_volume", "description": "Mutes the system volume.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "lock_laptop", "description": "Locks the computer.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "shutdown_laptop", "description": "Shuts down the computer.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "restart_laptop", "description": "Restarts the computer.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "read_notes", "description": "Reads all saved notes.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "clear_notes", "description": "Clears all saved notes.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "add_note", "description": "Saves a new note.", "parameters": {"type": "object", "properties": {"text": {"type": "string", "description": "The note text"}}, "required": ["text"]}}},
    {
        "type": "function",
        "function": {
            "name": "media_control",
            "description": "Controls global media playback in the background (play/pause, next track, previous track, stop, mute). Works with Spotify, Netflix, YouTube, and desktop players without needing window focus.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["play_pause", "play", "pause", "next", "previous", "stop", "mute"],
                        "description": "The media playback action to perform."
                    }
                },
                "required": ["action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "snap_window",
            "description": "Snaps or repositions an application window to an organized desktop layout (left half, right half, top half, bottom half, maximize, minimize, center).",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Application name or window title to snap (or 'current' for focused window)."
                    },
                    "position": {
                        "type": "string",
                        "enum": ["left", "right", "top", "bottom", "maximize", "minimize", "restore", "center"],
                        "description": "Target screen position or state."
                    }
                },
                "required": ["app_name", "position"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "organize_workspace",
            "description": "Arranges two applications side-by-side into a 50/50 split workspace layout on the primary display. Launches either app automatically if not open yet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "left_app": {
                        "type": "string",
                        "description": "The application name or window title to place on the left half of the display (e.g. 'code', 'calculator', 'notepad')."
                    },
                    "right_app": {
                        "type": "string",
                        "description": "The application name or window title to place on the right half of the display (e.g. 'cmd', 'terminal', 'chrome')."
                    }
                },
                "required": ["left_app", "right_app"]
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
            "description": "Smart AI Project Manager mode. Takes a project goal, synthesizes a Vision Specification with strict acceptance criteria and automated test commands, divides work across OpenCode CLI, VAVE Swarm, and OpenClaw, evaluates outputs, and loops critique remarks back until approved.",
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
            "name": "record_capability_gap",
            "description": "Logs an unsupported task, missing tool, or failed action as a capability gap for End-of-Day review and autonomous self-evolution.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_description": {"type": "string", "description": "The user request or task that could not be completed reliably."},
                    "missing_capability": {"type": "string", "description": "Concise title of the missing tool or feature (e.g. 'Telegram File Uploader', 'Docker Container Manager')."},
                    "reason": {"type": "string", "description": "Why current tools failed or were insufficient."},
                    "proposed_solution": {"type": "string", "description": "Technical design or blueprint for how VAVE should implement this capability."}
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
    {
        "type": "function",
        "function": {
            "name": "start_focus_mode",
            "description": "Enables timed Focus Mode (Do Not Disturb) for a number of minutes, holding non-security notices in digest.",
            "parameters": {
                "type": "object",
                "properties": {
                    "minutes": {"type": "number", "description": "Duration in minutes (default 25)."},
                    "reason": {"type": "string", "description": "Optional reason for focus session."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "stop_focus_mode",
            "description": "Turns off Focus Mode (Do Not Disturb) immediately.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "recall_clipboard_history",
            "description": "Recalls recent non-secret clipboard items (up to 10) or searches them by keyword.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Optional search keyword to match past clipboard items."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "daily_digest",
            "description": "Builds today's structured digest combining finished/failed tasks, held notifications, focus status, and undo count.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
]
