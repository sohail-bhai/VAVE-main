"""Reaching the person - tool schemas.

Desktop notifications, app watching and email. (Telegram tools were
decommissioned in Phase 2C.1; the mobile app and PWA are the phone.)
"""

NOTIFICATION_TOOLS = [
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
            "name": "watch_app_until_done",
            "description": "Watches an open desktop app or window (e.g. ChatGPT, Codex, PowerShell) in the background and sends a phone notification as soon as it finishes working.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Short app or window title to monitor (e.g. 'ChatGPT', 'Brave', 'Codex', 'PowerShell' — omit words like 'in browser' or 'working')."
                    },
                    "note": {
                        "type": "string",
                        "description": "Optional short reminder note to include in the completion alert."
                    }
                },
                "required": ["app_name"]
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
]
