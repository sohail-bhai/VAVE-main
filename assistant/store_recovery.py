"""Set a corrupt JSON store aside instead of crashing on it or overwriting it.

A store that is present but not valid JSON is moved to ``<name>.bad`` (or
``<name>.bad-<n>`` when that name is taken). It is never deleted: the user may
want to look at it, and the next save would otherwise replace it silently.
A missing file is normal (first run), and a file that cannot be read because
of permissions is left where it is: moving it would not repair anything.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# Sentence per store, kept for this process, so a Settings card or the doctor
# can still say "could not be read" after the bad file has been moved away.
_problems: Dict[str, str] = {}


def problem(path) -> str:
    """Why this store was set aside in this process, or '' when it was not."""
    return _problems.get(str(Path(path)), "")


def quarantine(path, error) -> str:
    """Move an unreadable store aside. Returns a sentence a user can read."""
    path = Path(path)
    sentence = _move_aside(path, error)
    _problems[str(path)] = sentence
    return sentence


def _move_aside(path: Path, error) -> str:
    target = path.with_name(path.name + ".bad")
    number = 2
    while target.exists():
        target = path.with_name(f"{path.name}.bad-{number}")
        number += 1
    try:
        os.replace(path, target)
    except OSError:
        logger.warning("Could not move unreadable %s aside", path, exc_info=True)
        return f"{path.name} could not be read: {error}"
    logger.warning("Unreadable %s moved aside to %s: %s", path.name, target.name, error)
    return f"{path.name} could not be read; kept as {target.name}"


def read_json(path, default: Any) -> Any:
    """Parsed JSON from ``path``.

    Missing or unreadable (permissions) gives ``default`` and leaves the file
    alone. Present but not valid JSON gives ``default`` and moves the file aside,
    so the caller's next save cannot overwrite the evidence.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    except OSError:
        logger.warning("Could not read %s", path, exc_info=True)
        return default
    except ValueError as error:  # not UTF-8
        quarantine(path, error)
        return default
    try:
        return json.loads(text)
    except ValueError as error:
        quarantine(path, error)
        return default


def kept_copies(path) -> List[Path]:
    """Set-aside copies of one store: ``<name>.bad``, ``<name>.bad-<n>``, ``<name>.corrupt``."""
    path = Path(path)
    if not path.parent.is_dir():
        return []
    found = set(path.parent.glob(path.name + ".bad*"))
    found.update(path.parent.glob(path.name + ".corrupt"))
    return sorted(found)
