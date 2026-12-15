"""Files, documents and notes - tool schemas.

Reading and writing what lives in folders, documents and the notebook.
"""

FILE_TOOLS = [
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
            "name": "ask_my_files",
            "description": (
                "Asks the user's own indexed folders (knowledge_folders) a question. "
                "Returns one short answer and up to three passages, each with the "
                "file path and line number. Use for questions about the user's own "
                "files and notes. Says 'not found' when no indexed file contains it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The question about the user's files"}
                },
                "required": ["question"]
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
    {"type": "function", "function": {"name": "read_notes", "description": "Reads all saved notes.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "clear_notes", "description": "Clears all saved notes.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "add_note", "description": "Saves a new note.", "parameters": {"type": "object", "properties": {"text": {"type": "string", "description": "The note text"}}, "required": ["text"]}}},
    {
        "type": "function",
        "function": {
            "name": "find_local_path",
            "description": (
                "Inspects open File Explorer folders on screen and searches local folders/drives "
                "for a file or directory by name (returns exact full paths). Call this BEFORE "
                "open_app('File Explorer') or list_directory('.') when looking for a folder or file."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Folder or file name (or partial name) to find. Omit to list currently open File Explorer folders."
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "compress_to_zip",
            "description": "Compresses a local folder or file into a verified .zip archive and returns the full path to the created .zip file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {
                        "type": "string",
                        "description": "Full path or folder/file name to compress (e.g. 'F:\\sohail\\AfterIF' or 'AFTERIF')."
                    },
                    "output_path": {
                        "type": "string",
                        "description": "Optional destination .zip path (defaults to '<source_path>.zip')."
                    }
                },
                "required": ["source_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "copy_file_to_clipboard",
            "description": (
                "Copies a local file (such as a .zip archive) onto the OS clipboard as a file drop "
                "so pressing 'ctrl+v' in ChatGPT, Brave, Chrome, Discord, or Explorer pastes the file."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Full path to the file (or filename) to copy to the clipboard."
                    }
                },
                "required": ["file_path"]
            }
        }
    },
]
