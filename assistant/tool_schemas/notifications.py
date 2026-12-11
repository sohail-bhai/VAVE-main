"""Reaching the person - tool schemas.

Telegram, desktop notifications and email.
"""

NOTIFICATION_TOOLS = [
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
