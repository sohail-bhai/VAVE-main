"""One entry in the schema the model is given, with less typing."""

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
