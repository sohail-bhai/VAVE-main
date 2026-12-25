"""Google Workspace - tool schemas.

Drive, Gmail, Calendar, Docs and Slides.
"""

GOOGLE_TOOLS = [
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
                    "start_time_str": {"type": "string", "description": "The start time in ISO 8601 format, e.g. 2024-05-15T10:00:00-07:00"}
                },
                "required": ["summary", "start_time_str"]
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
]
