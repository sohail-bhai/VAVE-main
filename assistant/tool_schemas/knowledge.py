"""Memory, lookup and the daily briefing - tool schemas.

What VAVE remembers, what it looks up, and what it tells you unprompted.
"""

KNOWLEDGE_TOOLS = [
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
            "name": "provide_morning_briefing",
            "description": "Synthesizes the user's weather, schedule, and unread emails into a concise briefing.",
            "parameters": {"type": "object", "properties": {}}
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
