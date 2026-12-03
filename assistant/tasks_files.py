"""Reading, inspecting and writing files on this machine.

Moved out of system_tasks as-is (roadmap R4.4): listing a folder, reading a
file, measuring one, and writing text or a spreadsheet. Nothing here calls a
sibling task or a shared OS primitive, so there is no facade to route through;
system_tasks re-exports every name here, so its callers do not change at all.
"""

from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

def list_directory(path="."):
    """Lists files and folders in a given directory."""
    import os
    try:
        items = os.listdir(path)
        return "\n".join(items) if items else "Directory is empty."
    except Exception as e:
        return f"Failed to list directory: {e}"

def read_file(path):
    """Reads the contents of a local file."""
    import os
    try:
        from assistant.guard import is_protected_read_path
        reason = is_protected_read_path(path)
        if reason:
            return f"Refusing to read {reason}."
    except Exception:
        logger.debug("read_file guard check failed", exc_info=True)
    try:
        if not os.path.exists(path):
            return "File not found."
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"Failed to read file: {e}"

def analyse_file(path, top=5):
    """Measured structure of a text file: size, lines, biggest sections.

    Asked which section of a long Markdown file is the longest, the 3B model
    read the whole file and guessed wrong. Counting is not a reasoning task:
    measure it and hand the model the numbers.
    """
    import re
    from pathlib import Path

    raw = str(path or "").strip()
    if not raw:
        return "FAILED: no file path was given."
    target = Path(raw)
    try:
        if not target.exists():
            return f"File not found: {raw}"
        if target.is_dir():
            return f"FAILED: {raw} is a folder. Use list_directory."
        blob = target.read_bytes()
    except OSError as error:
        return f"Failed to read file: {error}"
    # A workbook is not text. Decoding one produced 137 lines of zip garbage
    # and a confident "longest line" answer about it.
    if b"\x00" in blob[:4096]:
        return (f"FAILED: {raw} looks binary, not text. "
                f"Open it in its own app instead of analysing it as text.")
    text = blob.decode("utf-8", errors="replace")

    try:
        wanted = max(1, min(50, int(top)))
    except (TypeError, ValueError):
        wanted = 5

    suffix = target.suffix.lower()
    if suffix in (".csv", ".tsv"):
        import csv
        import io
        delimiter = "\t" if suffix == ".tsv" else ","
        try:
            rows = [[cell for cell in row]
                    for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
        except csv.Error as error:
            return f"Failed to parse {raw}: {error}"
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        width = max((len(row) for row in rows), default=0)
        header = [cell.strip() for cell in (rows[0] if rows else [])]
        report = [f"{raw}: {len(rows)} rows, {width} columns (measured)"]
        if header:
            report.append("Header: " + ", ".join(header[:20]))
        if len(rows) > 1 and width:
            totals = [0] * width
            for row in rows[1:]:
                for index, cell in enumerate(row[:width]):
                    totals[index] += len(cell)
            best = max(range(width), key=lambda index: totals[index])
            name = header[best] if best < len(header) else f"column {best + 1}"
            report.append(f"Largest column: {name} ({totals[best]} characters)")
        return "\n".join(report)

    if suffix == ".json":
        import json
        try:
            data = json.loads(text)
        except ValueError as error:
            return f"Failed to parse {raw} as JSON: {error}"
        report = [f"{raw}: {len(text)} characters, JSON {type(data).__name__}"]
        if isinstance(data, dict):
            report.append(f"{len(data)} top-level keys: "
                          + ", ".join(list(data)[:20]))
            lists = {key: len(value) for key, value in data.items()
                     if isinstance(value, list)}
            if lists:
                biggest = max(lists, key=lists.get)
                report.append(f"Largest list: {biggest} ({lists[biggest]} items)")
        elif isinstance(data, list):
            report.append(f"{len(data)} items")
            if data and isinstance(data[0], dict):
                report.append("Item keys: " + ", ".join(list(data[0])[:20]))
        return "\n".join(report)

    lines = text.splitlines()
    headings = [(match.start(), len(match.group(1)), match.group(2).strip())
                for match in re.finditer(r"(?m)^(#{1,6})[ \t]+(.+)$", text)]
    report = [f"{raw}: {len(text)} characters, {len(lines)} lines, "
              f"{len(headings)} headings"]
    if not headings:
        longest = max(lines, key=len, default="")
        report.append(f"No Markdown headings. Longest line: {len(longest)} "
                      f"characters: {longest[:100]}")
        return "\n".join(report)

    rows = []
    for index, (start, level, title) in enumerate(headings):
        end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
        body = text[start:end]
        rows.append((len(body), body.count("\n"), level, title))
    ranked = sorted(rows, reverse=True)
    for chars, count, level, title in ranked[:wanted]:
        report.append(f"  {'#' * level} {title}: {chars} characters, {count} lines")
    longest = ranked[0]
    smallest = ranked[-1]
    report.append(f"Longest section: {longest[3]} ({longest[0]} characters, "
                  f"{longest[1]} lines)")
    report.append(f"Shortest section: {smallest[3]} ({smallest[0]} characters)")
    return "\n".join(report)


def write_file(path, content):
    """Writes text content to a local file (overwrites if exists)."""
    try:
        from pathlib import Path
        target_path = Path(path)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)
        return f"Successfully wrote to {target_path}"
    except Exception as e:
        return f"Failed to write file: {e}"

def create_spreadsheet(path, rows, headers=None):
    """Write rows to a real CSV or XLSX file, which Excel opens directly.

    Typing a table into Excel key by key cannot be verified and mangles any
    cell containing a comma or a tab. A file can be checked afterwards, so
    the assistant can say what it actually produced instead of claiming a
    table exists.
    """
    import csv
    from pathlib import Path

    try:
        raw_path = str(path or "").strip()
        if not raw_path:
            return "FAILED: no file name was given."
        if not rows:
            return "FAILED: there are no rows to write."

        # Shape checks before anything is written: a string here would be
        # iterated character by character into a nonsense file that looks
        # saved, and the model would report success.
        if isinstance(rows, (str, bytes)) or not isinstance(rows, (list, tuple)):
            return ("FAILED: rows must be a list of rows, e.g. "
                    "[[1, 'a'], [2, 'b']].")
        if isinstance(headers, (str, bytes)):
            return "FAILED: headers must be a list of column names."

        target = Path(raw_path).expanduser()
        if target.suffix.lower() not in (".csv", ".tsv", ".xlsx"):
            target = target.with_suffix(".csv")

        clean_rows = []
        for row in rows:
            if isinstance(row, (list, tuple)):
                clean_rows.append(["" if cell is None else cell for cell in row])
            else:
                clean_rows.append([row])
        width = max(len(row) for row in clean_rows)
        clean_rows = [row + [""] * (width - len(row)) for row in clean_rows]

        target.parent.mkdir(parents=True, exist_ok=True)

        # A real workbook when the name asks for one. CSV is still the default
        # because it needs nothing installed, but a "budget.xlsx" request was
        # silently answered with a .csv file before this.
        if target.suffix.lower() == ".xlsx":
            try:
                from openpyxl import Workbook
            except ImportError:
                logger.info("openpyxl is missing; writing CSV instead of XLSX.")
                target = target.with_suffix(".csv")
            else:
                workbook = Workbook()
                sheet = workbook.active
                if headers:
                    sheet.append(list(headers))
                for row in clean_rows:
                    sheet.append(row)
                workbook.save(target)
                return (f"Saved {len(clean_rows)} rows x {width} columns to "
                        f"{target.resolve()}.")

        delimiter = "\t" if target.suffix.lower() == ".tsv" else ","
        with open(target, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=delimiter)
            if headers:
                writer.writerow(list(headers))
            writer.writerows(clean_rows)

        return (f"Saved {len(clean_rows)} rows x {width} columns to "
                f"{target.resolve()}.")
    except Exception as error:
        return f"FAILED: could not create the spreadsheet: {error}"
