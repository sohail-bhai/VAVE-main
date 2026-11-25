"""A guard for the shell tool.

`run_terminal_command` hands a string to the OS with `shell=True`. That is the
most direct way a model can damage this machine, and the policy tiers only
decide whether to ask a person - they do not know that `rm -rf /` is not a
normal command. This module does.

How it decides, and why in this shape:

* A command is cut into the segments a shell actually runs (`&&`, `||`, `;`,
  newline) and each segment is checked on its own. So `ls && rm -rf /` is
  refused, and a harmless `echo` cannot hide the destructive half.
* A segment is lowercased, whitespace-collapsed and stripped of the wrappers
  that change nothing (`sudo`, `cmd /c`, `sh -c`), then matched from the start.
  Anchored matching is why `echo halt` is not a shutdown and
  `grep "rm -rf /" notes.txt` is not a delete.
* Recursive deletes are judged by their target, not by every word in the line:
  root, home, wildcard and absolute drive paths are refused; relative paths
  such as `rm -rf ./build` are not.

It is still a blocklist of accidents, not a sandbox. A blocklist cannot be
complete, and pretending otherwise would be worse than saying so. Every refusal
is returned as text so the agent can see the reason and choose another route.

    from assistant.shell_guard import check
    allowed, reason = check("del /f /s /q C:\\\\")
"""

from __future__ import annotations

import re

# Only the separators a shell uses to start another command. A single `|` is
# deliberately not a separator: `curl ... | sh` is one piped command, and
# splitting it would hide the rule that refuses it.
_SEGMENT = re.compile(r"&&|\|\||[;\n]")

# Wrappers that do not change what runs. `powershell` is not here: an encoded
# PowerShell call is only recognisable while the word is still in front. `call`
# and `start` are cmd wrappers that must come off first, or `call powershell
# -enc ...` would look like an unknown command instead of an encoded one.
_WRAPPERS = ("sudo ", "doas ", "cmd /c ", "cmd.exe /c ", "cmd /k ",
             "cmd.exe /k ", "call ", "start ", "sh -c ", "bash -c ")

_DRIVE_ABSOLUTE = re.compile(r"^[a-z]:[\\/]")


def _normalise(part):
    segment = " ".join(str(part or "").split()).strip().strip("\"'()").lower()
    changed = True
    while changed:
        changed = False
        for prefix in _WRAPPERS:
            if segment.startswith(prefix):
                segment = segment[len(prefix):].strip()
                changed = True
    return segment


def _segments(command):
    return [s for s in (_normalise(part) for part in _SEGMENT.split(command)) if s]


def _absolute_target(token):
    """A path that names a whole machine or a drive, not a folder in a project."""
    target = token.strip("\"'")
    if target in ("/", "/*", "*", "~"):
        return True
    if target.startswith("~/"):
        return True
    if _DRIVE_ABSOLUTE.match(target):
        return True
    return target.startswith("/") and target.count("/") <= 2


def _recursive_delete(segment):
    """Whether this segment deletes a root, home or absolute path recursively."""
    parts = segment.split()
    if not parts:
        return False
    verb, rest = parts[0].lower().rstrip(",;"), parts[1:]
    if verb in ("rm", "remove-item", "ri"):
        # PowerShell rm/remove-item with -recurse: the alias rm and the
        # full name both take the same flags. Unix-style short flags pack
        # (rm -rf), so a substring 'r' is the rule there; -Force would
        # false-positive on that, so PowerShell spells recursion out.
        flags = [p.lower() for p in rest if p.startswith("-")]
        targets = [p for p in rest if not p.startswith("-")]
        if verb == "rm":
            recursive = any("r" in flag for flag in flags)
        else:
            recursive = any(flag in ("-r", "-recurse") for flag in flags)
    elif verb in ("rd", "rmdir", "del", "erase"):
        flags = [p for p in rest if p.startswith("/") or p.startswith("-")]
        targets = [p for p in rest if not (p.startswith("/") or p.startswith("-"))]
        recursive = any("s" in flag.lower() for flag in flags)
    else:
        return False
    if not recursive or not targets:
        return False
    return any(_absolute_target(target) for target in targets)


# Each rule is a whole-command disaster, matched at the start of one segment.
_ANCHORED = (
    (re.compile(r"^format\s+[a-z]:"), "formatting a drive"),
    (re.compile(r"^mkfs(?:\.\w+)?\b"), "formatting a filesystem"),
    (re.compile(r"^diskpart\b|^clean\s+all\b"), "raw disk partitioning"),
    (re.compile(r"^bcdedit\b"), "editing the boot configuration"),
    (re.compile(r"^cipher\s+/w\b"), "wiping free space"),
    (re.compile(r"^reg\s+delete\s+(?:hklm|hkey_local_machine)\b"),
     "deleting a machine-wide registry key"),
    (re.compile(r"^shutdown\s+(?:/s|/p|-s|-h)\b|^halt\b|^poweroff\b"),
     "shutting the machine down"),
    (re.compile(r"^chmod\s+-R\s+777\s+/\s*$"), "opening the filesystem to everyone"),
    (re.compile(r"^powershell(?:\.exe)?\b[^\n]*\s-(?:e|enc|encodedcommand)\b"),
     "an encoded PowerShell command"),
)

# Rules about the shape of the whole line rather than one command in it.
_WHOLE = (
    (re.compile(r"\b(?:curl|wget)\b[^|]*\|\s*(?:sudo\s+)?(?:ba|z|k|da)?sh\b"),
     "piping a download into a shell"),
    (re.compile(r"\b(?:invoke-expression|iex)\b"), "evaluating a downloaded expression"),
    (re.compile(r":\(\)\s*\{\s*:\|:&\s*\}"), "a fork bomb"),
)


def check(command):
    """(allowed, reason). An empty command is refused, not run."""
    text = str(command or "").strip()
    if not text:
        return False, "the command was empty"

    segments = _segments(text)
    for rule, reason in _WHOLE:
        if rule.search(text.lower()):
            return False, reason

    for segment in segments:
        if _recursive_delete(segment):
            return False, "a recursive delete of a root, home or drive path"
        for rule, reason in _ANCHORED:
            if rule.search(segment):
                return False, reason
    return True, ""


def describe_refusal(reason):
    return (f"Refused to run that command: {reason}. Nothing was executed. "
            f"If this is really needed, run it yourself in a terminal.")
