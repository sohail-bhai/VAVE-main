"""Reading, inspecting and writing files on this machine.

Moved out of system_tasks as-is (roadmap R4.4): listing a folder, reading a
file, measuring one, and writing text or a spreadsheet. Nothing here calls a
sibling task or a shared OS primitive, so there is no facade to route through;
system_tasks re-exports every name here, so its callers do not change at all.
"""

from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

def _fsync_file(handle) -> bool:
    """Flush OS buffers to storage.

    Returns True when fsync succeeded, False when the underlying filesystem
    explicitly reports fsync unsupported (EINVAL/ENOSYS/ENOTSUP/EOPNOTSUPP).
    Genuine storage failures (EIO, ENOSPC, EDQUOT, EROFS, EACCES, EPERM, etc.)
    are re-raised so callers preserve original data instead of swapping in an
    unpersisted or corrupted file.
    """
    import errno
    import os

    unsupported = {
        code for code in (
            getattr(errno, "EINVAL", None),
            getattr(errno, "ENOSYS", None),
            getattr(errno, "ENOTSUP", None),
            getattr(errno, "EOPNOTSUPP", None),
        ) if code is not None
    }
    handle.flush()
    try:
        os.fsync(handle.fileno())
        return True
    except OSError as err:
        if err.errno in unsupported:
            logger.debug("fsync unsupported on fd (errno=%s); continuing without durability claim.", err.errno)
            return False
        raise


def _publish_create_only(tmp_name: str, target_path, data: bytes | None = None) -> None:
    """Atomically publish `tmp_name` to `target_path` without overwriting.

    Uses os.link() (atomic create-only on NTFS and POSIX) so a concurrent
    destination creator causes FileExistsError instead of being overwritten.
    When os.link() is unsupported and `data` is supplied, falls back to
    O_CREAT|O_EXCL direct write with ownership-safe rollback on write/fsync
    failure and always removes `tmp_name` once published.
    """
    import errno
    import os

    def _cleanup_tmp() -> None:
        try:
            if tmp_name and os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            logger.debug("Temp cleanup after create-only publish failed for %s", tmp_name, exc_info=True)

    def _write_excl_fallback() -> None:
        # Note: When os.link() is unavailable, O_CREAT|O_EXCL prevents overwriting
        # an existing destination, though write+fsync happens directly at the target
        # path (non-atomic window). On failure, rollback unlinks ONLY when
        # (st_ino, st_dev) proves this fd still owns the destination path.
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
        fd = os.open(str(target_path), flags)
        fd_owned = True
        created_ino = None
        created_dev = None
        published = False
        try:
            try:
                st = os.fstat(fd)
                if st.st_ino:
                    created_ino = st.st_ino
                    created_dev = st.st_dev
            except OSError:
                logger.debug("fstat failed on O_EXCL fd for %s", target_path, exc_info=True)
            handle = os.fdopen(fd, "wb")
            fd_owned = False
            with handle:
                handle.write(data)
                _fsync_file(handle)
            published = True
        except BaseException as exc:
            if fd_owned:
                try:
                    os.close(fd)
                except OSError:
                    logger.debug("fd close failed on O_EXCL fallback for %s", target_path, exc_info=True)
            if not published:
                if created_ino is None:
                    raise RuntimeError(
                        f"Uncertain publication: write failed and ownership of '{target_path}' "
                        f"could not be verified for rollback ({exc})."
                    ) from exc
                try:
                    cur = os.stat(str(target_path))
                    if cur.st_ino == created_ino and cur.st_dev == created_dev:
                        os.unlink(str(target_path))
                    else:
                        logger.warning(
                            "Destination %s changed identity during failed O_EXCL rollback; leaving file untouched.",
                            target_path,
                        )
                        raise RuntimeError(
                            f"Uncertain publication: write failed and '{target_path}' was modified concurrently ({exc})."
                        ) from exc
                except FileNotFoundError:
                    logger.debug("Destination %s already absent during O_EXCL rollback.", target_path)
                except OSError as rm_err:
                    raise RuntimeError(
                        f"Uncertain publication: write failed and partial '{target_path}' could not be removed ({rm_err})."
                    ) from exc
            raise
        if published:
            _cleanup_tmp()

    unsupported = {
        code for code in (
            getattr(errno, "ENOSYS", None),
            getattr(errno, "ENOTSUP", None),
            getattr(errno, "EOPNOTSUPP", None),
            getattr(errno, "EXDEV", None),
        ) if code is not None
    }
    try:
        os.link(tmp_name, target_path)
    except FileExistsError:
        raise FileExistsError(f"Refusing to overwrite existing file '{target_path}'.")
    except (AttributeError, NotImplementedError) as link_err:
        if data is None:
            raise FileExistsError(f"Cannot safely create '{target_path}' without overwrite support: {link_err}") from link_err
        _write_excl_fallback()
        return
    except OSError as err:
        if err.errno in unsupported and data is not None:
            _write_excl_fallback()
            return
        raise
    else:
        _cleanup_tmp()


def _atomic_write_bytes(target_path, data: bytes, *, overwrite: bool = True,
                        expected_mtime_ns: int | None = None,
                        expected_size: int | None = None) -> None:
    """Atomically write `data` to `target_path` via sibling temp file.

    Uses atomic create-only publication (`os.link`) when `overwrite=False` so a
    concurrent destination creator can never be clobbered. On `overwrite=True`,
    preserves existing file mode, enforces optional concurrency guards, and
    propagates genuine `os.fsync()` storage errors.
    """
    import os
    import stat
    import tempfile
    from pathlib import Path

    target = Path(target_path)
    existing_mode = None
    had_target = target.exists()
    if had_target:
        if not overwrite:
            raise FileExistsError(f"Refusing to overwrite existing file '{target}'.")
        st = target.stat()
        if expected_mtime_ns is not None and st.st_mtime_ns != expected_mtime_ns:
            raise RuntimeError(f"Concurrent modification detected on '{target}' (mtime changed).")
        if expected_size is not None and st.st_size != expected_size:
            raise RuntimeError(f"Concurrent modification detected on '{target}' (size changed).")
        if not (st.st_mode & stat.S_IWUSR):
            raise PermissionError(f"Destination '{target}' is read-only.")
        existing_mode = stat.S_IMODE(st.st_mode)

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            _fsync_file(handle)
        if existing_mode is not None:
            try:
                os.chmod(tmp_name, existing_mode)
            except OSError:
                logger.debug("chmod preserve skipped for %s", tmp_name, exc_info=True)
        if not overwrite:
            _publish_create_only(tmp_name, target, data=data)
            tmp_name = None
            return
        if expected_mtime_ns is not None or expected_size is not None:
            if not target.exists():
                if had_target:
                    raise RuntimeError(f"Destination '{target}' was removed during guarded update.")
            else:
                st_now = target.stat()
                if expected_mtime_ns is not None and st_now.st_mtime_ns != expected_mtime_ns:
                    raise RuntimeError(f"Concurrent modification detected on '{target}' before replace.")
                if expected_size is not None and st_now.st_size != expected_size:
                    raise RuntimeError(f"Concurrent modification detected on '{target}' before replace.")
        os.replace(tmp_name, target)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
            except OSError:
                logger.debug("Temp cleanup failed for %s", tmp_name, exc_info=True)


def list_directory(path="."):
    """Lists files and folders in a given directory."""
    import os
    try:
        raw = str(path or "").strip() or "."
        if not os.path.exists(raw):
            return f"Failed to list directory: path not found ({raw})."
        if not os.path.isdir(raw):
            return f"Failed to list directory: '{raw}' is a file, not a folder."
        items = os.listdir(raw)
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
        if os.path.isdir(path):
            return f"Failed to read file: '{path}' is a folder, not a file."
        with open(path, "rb") as f:
            blob = f.read()
        if b"\x00" in blob[:4096]:
            return f"Failed to read file: '{path}' appears to be binary data, not text."
        try:
            return blob.decode("utf-8-sig") if blob.startswith(b"\xef\xbb\xbf") else blob.decode("utf-8")
        except UnicodeDecodeError as enc_err:
            return f"Failed to read file: '{path}' is not valid UTF-8 text ({enc_err})."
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
    text = blob.decode("utf-8-sig", errors="replace")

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


def write_file(path, content, *, overwrite=True, expected_mtime_ns=None, expected_size=None):
    """Writes text content atomically to a local file (overwrites if exists)."""
    from assistant import call_context
    try:
        from pathlib import Path
        call_context.check_cancelled()
        raw = str(path or "").strip()
        if not raw:
            return "Failed to write file: no file path was given."
        if content is None:
            return "Failed to write file: content cannot be None."
        body = str(content)
        encoded = body.encode("utf-8")
        target_path = Path(raw)
        if target_path.exists() and target_path.is_dir():
            return f"Failed to write file: '{target_path}' is a folder, not a file."
        call_context.check_cancelled()
        _atomic_write_bytes(
            target_path,
            encoded,
            overwrite=overwrite,
            expected_mtime_ns=expected_mtime_ns,
            expected_size=expected_size,
        )
        if not target_path.exists() or target_path.stat().st_size != len(encoded):
            return f"Failed to verify written file at {target_path}."
        return f"Successfully wrote to {target_path}"
    except call_context.Cancelled:
        raise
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
                import io
                workbook = Workbook()
                sheet = workbook.active
                if headers:
                    sheet.append(list(headers))
                for row in clean_rows:
                    sheet.append(row)
                buf = io.BytesIO()
                workbook.save(buf)
                _atomic_write_bytes(target, buf.getvalue())
                if not target.exists() or target.stat().st_size <= 0:
                    return f"FAILED: spreadsheet verification failed at {target}."
                return (f"Saved {len(clean_rows)} rows x {width} columns to "
                        f"{target.resolve()}.")

        import io
        delimiter = "\t" if target.suffix.lower() == ".tsv" else ","
        text_buf = io.StringIO(newline="")
        writer = csv.writer(text_buf, delimiter=delimiter)
        if headers:
            writer.writerow(list(headers))
        writer.writerows(clean_rows)
        encoded = text_buf.getvalue().encode("utf-8")
        _atomic_write_bytes(target, encoded)
        if not target.exists() or target.stat().st_size != len(encoded):
            return f"FAILED: spreadsheet verification failed at {target}."

        return (f"Saved {len(clean_rows)} rows x {width} columns to "
                f"{target.resolve()}.")
    except Exception as error:
        return f"FAILED: could not create the spreadsheet: {error}"


_SKIP_SEARCH_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".cxx",
    "$recycle.bin", "system volume information", "appdata", "windows",
    "program files", "program files (x86)", "programdata", "android",
})


def _open_explorer_folders() -> list[str]:
    """Return filesystem folder paths currently open in Windows File Explorer."""
    import os
    if os.name != "nt":
        return []
    paths: list[str] = []
    seen: set[str] = set()
    com_init = False
    pythoncom = None
    try:
        import pythoncom as _pythoncom
        import win32com.client
        pythoncom = _pythoncom
        pythoncom.CoInitialize()
        com_init = True
        shell = win32com.client.Dispatch("Shell.Application")
        for window in shell.Windows():
            try:
                folder = getattr(getattr(window, "Document", None), "Folder", None)
                self_item = getattr(folder, "Self", None)
                folder_path = str(getattr(self_item, "Path", "") or "").strip()
                if folder_path and os.path.isdir(folder_path):
                    norm = os.path.normcase(os.path.abspath(folder_path))
                    if norm not in seen:
                        seen.add(norm)
                        paths.append(os.path.abspath(folder_path))
            except Exception:
                continue
    except Exception:
        logger.debug("Could not inspect open Explorer windows", exc_info=True)
    finally:
        if com_init and pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                logger.debug("COM cleanup skipped.", exc_info=True)
    return paths


def _local_search_roots() -> list[str]:
    """Ordered search roots: open Explorer windows first, then user folders and drives."""
    import os
    from pathlib import Path

    roots: list[str] = []
    seen: set[str] = set()

    def _add(raw_path: str) -> None:
        if not raw_path or not os.path.isdir(raw_path):
            return
        resolved = os.path.abspath(raw_path)
        key = os.path.normcase(resolved)
        if key not in seen:
            seen.add(key)
            roots.append(resolved)

    for exp in _open_explorer_folders():
        _add(exp)

    home = Path.home()
    for rel in (
        home / "Desktop",
        home / "Downloads",
        home / "Documents",
        home / "OneDrive" / "Desktop",
        home / "OneDrive" / "Documents",
    ):
        _add(str(rel))

    _add(os.getcwd())

    if os.name == "nt":
        for drive in ("D:\\", "E:\\", "F:\\"):
            _add(drive)

    return roots


def _find_matching_paths(name: str, max_results: int = 12, max_depth: int = 3) -> list[str]:
    """Find files or folders matching `name` across open Explorer and local roots."""
    import os
    from collections import deque
    from assistant import guard

    raw = str(name or "").strip().strip('"').strip("'")
    if not raw:
        return []

    if os.path.exists(raw):
        abs_raw = os.path.abspath(raw)
        if not guard.is_protected_read_path(abs_raw):
            return [abs_raw]
        return []

    needle = raw.lower()
    exact_hits: list[str] = []
    partial_hits: list[str] = []
    seen: set[str] = set()

    def _record(candidate: str, is_exact: bool) -> None:
        if guard.is_protected_read_path(candidate):
            return
        norm = os.path.normcase(candidate)
        if norm in seen:
            return
        seen.add(norm)
        if is_exact:
            exact_hits.append(candidate)
        else:
            partial_hits.append(candidate)

    for root in _local_search_roots():
        queue: deque[tuple[str, int]] = deque([(root, 0)])
        while queue and (len(exact_hits) + len(partial_hits)) < max_results * 2:
            current_dir, depth = queue.popleft()
            try:
                entries = list(os.scandir(current_dir))
            except OSError:
                continue
            for entry in entries:
                entry_name = entry.name
                low = entry_name.lower()
                if low == needle:
                    _record(entry.path, is_exact=True)
                elif needle in low:
                    _record(entry.path, is_exact=False)
                if (
                    entry.is_dir(follow_symlinks=False)
                    and depth + 1 < max_depth
                    and low not in _SKIP_SEARCH_DIRS
                    and not low.startswith(".")
                ):
                    queue.append((entry.path, depth + 1))
        if exact_hits:
            break

    return (exact_hits + partial_hits)[:max_results]


def find_local_path(name: str = "") -> str:
    """Inspect open File Explorer folders or find a local file/folder by name."""
    import os
    from assistant import guard

    query = str(name or "").strip().strip('"').strip("'")
    if not query:
        open_folders = _open_explorer_folders()
        if not open_folders:
            from pathlib import Path
            open_folders = [
                str(p) for p in (Path.home() / "Desktop", Path.home() / "Downloads", Path.home() / "Documents")
                if p.exists()
            ]
        if not open_folders:
            return "FAILED: No open File Explorer folders were found."
        blocks = []
        for folder in open_folders[:4]:
            try:
                items = sorted(os.listdir(folder))[:25]
                listing = ", ".join(items) if items else "(empty)"
            except OSError as exc:
                listing = f"(unreadable: {exc})"
            blocks.append(f"{folder}: {listing}")
        return "Open Explorer / user folders:\n" + "\n".join(blocks)

    matches = _find_matching_paths(query)
    if not matches:
        return (
            f"FAILED: Could not find any file or folder matching '{query}' "
            "in open File Explorer windows or local folders."
        )
    lines = []
    for item in matches:
        if guard.is_protected_read_path(item):
            continue
        kind = "[dir] " if os.path.isdir(item) else "[file]"
        lines.append(f"{kind} {item}")
    if not lines:
        return f"FAILED: '{query}' points to a protected path."
    return f"Found {len(lines)} local match(es) for '{query}':\n" + "\n".join(lines)


def _format_bytes(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def compress_to_zip(source_path: str, output_path: str = "", *, overwrite: bool = True) -> str:
    """Compress a file or folder into a verified .zip archive atomically."""
    import os
    import tempfile
    import zipfile
    from pathlib import Path
    from assistant import call_context, guard

    raw_src = str(source_path or "").strip().strip('"').strip("'")
    if not raw_src:
        return "FAILED: No source_path was given to compress."

    if os.path.exists(raw_src):
        resolved_src = os.path.abspath(raw_src)
    else:
        candidates = _find_matching_paths(raw_src, max_results=5)
        if not candidates:
            return f"FAILED: Could not find '{raw_src}' to compress."
        exact_matches = [c for c in candidates if Path(c).name.lower() == raw_src.lower()]
        if len(exact_matches) > 1:
            return "FAILED: Multiple exact matches found; pass the full path:\n" + "\n".join(exact_matches)
        if len(candidates) > 1 and not exact_matches:
            return "FAILED: Multiple matches found; pass the full path:\n" + "\n".join(candidates)
        resolved_src = exact_matches[0] if exact_matches else candidates[0]

    protected_src = guard.is_protected_read_path(resolved_src)
    if protected_src:
        return f"FAILED: Refusing to compress {protected_src}."

    src_path = Path(resolved_src)
    src_resolved = src_path.resolve()
    if output_path and str(output_path).strip():
        dest = Path(str(output_path).strip().strip('"').strip("'")).expanduser()
        if dest.suffix.lower() != ".zip":
            dest = dest.with_suffix(".zip")
    elif src_path.is_dir():
        dest = src_path.parent / f"{src_path.name}.zip"
    elif src_path.suffix.lower() == ".zip":
        return (
            f"FAILED: Source '{src_path}' is already a .zip file; "
            "specify a distinct output_path so the archive is not replaced by itself."
        )
    else:
        dest = src_path.with_suffix(".zip")

    dest_resolved = dest.resolve()
    if src_resolved == dest_resolved:
        return f"FAILED: Archive output path '{dest}' cannot be the same as source '{src_path}'."
    if src_path.exists() and dest.exists():
        try:
            if os.path.samefile(src_path, dest):
                return f"FAILED: Archive output path '{dest}' aliases source '{src_path}'."
        except OSError:
            logger.debug("samefile check failed for %s and %s", src_path, dest, exc_info=True)
    if src_path.is_dir() and src_resolved in dest_resolved.parents:
        return f"FAILED: Archive output path '{dest}' cannot be inside source folder '{src_path}'."

    if not overwrite and dest.exists():
        return f"FAILED: Refusing to overwrite existing archive '{dest}'."

    denied, reason = guard._is_hard_denied("compress_to_zip", {"output_path": str(dest), "source_path": str(src_path)})
    if denied:
        return f"FAILED: {reason}"

    def _write_member_streaming(zf: zipfile.ZipFile, file_p: Path, arcname: str) -> None:
        info = zipfile.ZipInfo.from_file(file_p, arcname=arcname)
        info.compress_type = zipfile.ZIP_DEFLATED
        with open(file_p, "rb") as src_f, zf.open(info, "w") as dst_f:
            while True:
                call_context.check_cancelled()
                chunk = src_f.read(65536)
                if not chunk:
                    break
                dst_f.write(chunk)

    tmp_name = None
    try:
        call_context.check_cancelled()
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
        os.close(fd)
        tmp_resolved = Path(tmp_name).resolve()
        archived_files = 0
        expected_entries: set[str] = set()
        skipped_protected: list[str] = []

        with zipfile.ZipFile(tmp_name, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if src_path.is_file():
                call_context.check_cancelled()
                _write_member_streaming(zf, src_path, src_path.name)
                expected_entries.add(src_path.name.replace("\\", "/"))
                archived_files = 1
            else:
                has_entries = False
                for root, dirs, files in os.walk(src_resolved):
                    call_context.check_cancelled()
                    root_path = Path(root)
                    if not dirs and not files:
                        rel_dir = str(root_path.relative_to(src_resolved.parent)).replace("\\", "/") + "/"
                        zf.writestr(rel_dir, "")
                        expected_entries.add(rel_dir)
                        has_entries = True
                    for filename in files:
                        call_context.check_cancelled()
                        file_p = root_path / filename
                        file_res = file_p.resolve()
                        if file_res == dest_resolved or file_res == tmp_resolved:
                            continue
                        if guard.is_protected_read_path(str(file_p)):
                            skipped_protected.append(str(file_p.relative_to(src_resolved)))
                            continue
                        rel = str(file_p.relative_to(src_resolved.parent)).replace("\\", "/")
                        _write_member_streaming(zf, file_p, rel)
                        expected_entries.add(rel)
                        archived_files += 1
                        has_entries = True
                if not has_entries:
                    empty_name = f"{src_path.name}/"
                    zf.writestr(empty_name, "")
                    expected_entries.add(empty_name)

        with open(tmp_name, "r+b") as sync_fh:
            _fsync_file(sync_fh)

        with zipfile.ZipFile(tmp_name, "r") as check_zf:
            bad_member = check_zf.testzip()
            if bad_member is not None:
                return f"FAILED: Zip integrity check failed on member '{bad_member}'."
            actual_entries = {name.replace("\\", "/") for name in check_zf.namelist()}
            missing = expected_entries - actual_entries
            if missing:
                return f"FAILED: Zip archive is missing expected entries: {sorted(missing)[:5]}"

        if overwrite:
            os.replace(tmp_name, dest)
            tmp_name = None
        else:
            _publish_create_only(tmp_name, dest, data=None)
            tmp_name = None

        if not dest.exists() or dest.stat().st_size <= 0:
            return f"FAILED: Zip archive was not created at {dest}."
        note = (
            f" (skipped {len(skipped_protected)} protected file(s))"
            if skipped_protected else ""
        )
        return (
            f"Compressed '{src_path}' into '{dest}' "
            f"({archived_files} file(s), {_format_bytes(dest.stat().st_size)}){note}."
        )
    except call_context.Cancelled:
        raise
    except Exception as error:
        return f"FAILED: Could not compress '{src_path}': {error}"
    finally:
        if tmp_name and os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                logger.debug("Temp zip cleanup failed for %s", tmp_name, exc_info=True)


def copy_file_to_clipboard(file_path: str) -> str:
    """Copy a local file onto the OS clipboard as a file drop so Ctrl+V uploads/pastes it."""
    import os
    import subprocess
    from pathlib import Path
    from assistant import guard

    raw = str(file_path or "").strip().strip('"').strip("'")
    if not raw:
        return "FAILED: No file_path was given."

    if os.path.exists(raw):
        target = Path(raw).resolve()
    else:
        matches = _find_matching_paths(raw, max_results=5)
        if not matches:
            return f"FAILED: File not found: {raw}"
        exact_matches = [m for m in matches if Path(m).name.lower() == raw.lower()]
        if len(exact_matches) > 1:
            return "FAILED: Multiple exact matches found; pass the full path:\n" + "\n".join(exact_matches)
        if len(matches) > 1 and not exact_matches:
            return "FAILED: Multiple matches found; pass the full path:\n" + "\n".join(matches)
        target = Path(exact_matches[0] if exact_matches else matches[0]).resolve()

    if not target.exists():
        return f"FAILED: File not found: {target}"
    protected = guard.is_protected_read_path(str(target))
    if protected:
        return f"FAILED: Refusing to copy {protected}."

    if os.name != "nt":
        return f"FAILED: File-drop clipboard copy is only supported on Windows (file ready at {target})."

    env = dict(os.environ)
    env["VAVE_CLIP_PATH"] = str(target)
    ps_cmd = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$sc = New-Object System.Collections.Specialized.StringCollection; "
        "$sc.Add($env:VAVE_CLIP_PATH) | Out-Null; "
        "[System.Windows.Forms.Clipboard]::SetFileDropList($sc)"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-STA", "-Command", ps_cmd],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode != 0:
            err = (completed.stderr or completed.stdout or "").strip()
            return f"FAILED: Could not copy file to clipboard: {err or completed.returncode}"
        return (
            f"Copied file '{target}' to clipboard. "
            "Focus the target window and press 'ctrl+v' to paste/upload it."
        )
    except Exception as error:
        return f"FAILED: Could not copy file to clipboard: {error}"
