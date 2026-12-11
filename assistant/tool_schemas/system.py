"""The machine itself - tool schemas.

Apps, windows, power, sound, the watchdog, Focus Mode and settings.
"""

SYSTEM_TOOLS = [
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
    {"type": "function", "function": {"name": "tell_date", "description": "Speaks the current date.", "parameters": {"type": "object", "properties": {}}}},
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
    {"type": "function", "function": {"name": "mute_volume", "description": "Mutes the system volume.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "lock_laptop", "description": "Locks the computer.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "shutdown_laptop", "description": "Shuts down the computer.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "restart_laptop", "description": "Restarts the computer.", "parameters": {"type": "object", "properties": {}}}},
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
            "name": "focus_browser_tab",
            "description": "Focuses an already-open desktop browser (e.g. Brave, Chrome, Edge) and switches directly to a tab by its visible tab title or site name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tab_name": {"type": "string", "description": "Tab title or site fragment to activate (e.g. 'ChatGPT', 'WhatsApp', 'Brainstorm')."},
                    "browser": {"type": "string", "description": "Browser window name (defaults to 'brave')."}
                },
                "required": ["tab_name"]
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
]
