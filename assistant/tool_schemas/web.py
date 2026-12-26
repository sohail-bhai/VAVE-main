"""Browsing, the web API, code hosts and the home - web tool schemas.

Written out with the same shape as the rest, just built by a helper because
there are a lot of them.
"""

from assistant.tool_schemas.common import _tool

WEB_TOOLS = [
    _tool("browse", "Open a web page in the real browser and read what is on it. "
          "Use this whenever the user names a website or asks you to look something "
          "up on a specific site.",
          {"url": {"type": "string", "description": "The address to open."}},
          ["url"]),
    _tool("browser_read", "Read the page that is currently open again, without "
          "clicking anything. Use `full` when you need the whole page.",
          {"full": {"type": "boolean", "description": "Read the long version."}}),
    _tool("browser_elements", "List interactive elements on the current page, "
          "numbered. Supports optional text filtering and pagination when a page "
          "has more elements than fit in one window.",
          {"query": {"type": "string", "description": "Optional text filter for labels or roles."},
           "offset": {"type": "integer", "description": "Zero-based start offset for pagination."},
           "limit": {"type": "integer", "description": "Maximum elements to return (default 60)."}}),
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
