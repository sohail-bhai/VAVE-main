"""The screen, the mouse and the keyboard - tool schemas.

Everything that touches what is on the display or in the clipboard.
"""

DESKTOP_TOOLS = [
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
            "name": "click_element",
            "description": "Clicks a button, menu item, link, tab or checkbox by its visible label. PREFER THIS over click_at: you name the button and ALINA finds it, so there are no coordinates to get wrong. Use the label exactly as get_clickable_elements printed it.",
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
]
