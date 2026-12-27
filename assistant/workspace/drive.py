"""Google Drive Gateway Engine.

Supports searching files, reading content/metadata, uploading documents,
and listing drive directories.

WP-3F.1 / DEF-04 contract:
- Live API failures NEVER fall back to example data.
- Disconnected Drive returns explicit ``not_configured``/``needs_auth``/``auth_expired``
  unless ``demo_commands_enabled`` is explicitly ``True``.
- Demo responses carry ``live=False, demo=True, status="demo"`` and a notice.
"""

import datetime
import io
import logging
import uuid
from typing import Any, Dict, List

from assistant.workspace.auth import get_auth_generation, get_google_service
from assistant.workspace.result import (
    STATUS_LIVE,
    WorkspaceList,
    api_error_list,
    api_error_result,
    cancelled_result,
    demo_dict,
    demo_list,
    disconnected_list,
    disconnected_result,
    is_cancelled,
    is_demo_enabled,
    workspace_result,
)

logger = logging.getLogger(__name__)

# In-memory mock storage for explicit opt-in demo mode only
_INITIAL_MOCK_DRIVE_FILES: List[Dict[str, Any]] = [
    {
        "id": "mock_drive_001",
        "name": "Hackwave_Final_Presentation.pptx",
        "mimeType": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "modifiedTime": "2026-09-04T12:00:00Z",
        "size": "4251820",
        "content": "Hackwave 2026 Final Pitch Deck: AI Control Plane Architecture & Differentiators."
    },
    {
        "id": "mock_drive_002",
        "name": "System_Architecture_Specs.pdf",
        "mimeType": "application/pdf",
        "modifiedTime": "2026-09-03T18:30:00Z",
        "size": "1048576",
        "content": "Control Core specifications, Zero-Trust Safety Gate, and Agent Mesh Protocols."
    },
    {
        "id": "mock_drive_003",
        "name": "Project_Roadmap_Q3.docx",
        "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "modifiedTime": "2026-09-02T15:15:00Z",
        "size": "512000",
        "content": "Roadmap: Google Workspace Gateway, Autonomous Overwatch, and Phone Approval."
    }
]

_mock_drive_files: List[Dict[str, Any]] = [dict(f) for f in _INITIAL_MOCK_DRIVE_FILES]


def reset_mock_drive_files():
    """Resets mock drive files to pristine state for test isolation."""
    global _mock_drive_files
    _mock_drive_files = [dict(f) for f in _INITIAL_MOCK_DRIVE_FILES]


def _escape_drive_query(value: str) -> str:
    return str(value or "").replace("\\", "\\\\").replace("'", "\\'")


def search_drive(query: str, limit: int = 10) -> WorkspaceList:
    """Searches Google Drive files by name or full-text query."""
    clean_query = str(query or "").strip()
    if not clean_query:
        return WorkspaceList(
            (), live=False, demo=False, ok=False, status="error",
            notice="Search query is required.", error="Search query is required.",
        )
    if is_cancelled():
        env = cancelled_result("Google Drive", "search")
        return WorkspaceList((), live=False, demo=False, ok=False, status=env["status"], notice=env["notice"], error=env["error"])

    service = get_google_service("drive", "v3")
    if service is not None:
        try:
            escaped_q = _escape_drive_query(clean_query)
            q_str = f"name contains '{escaped_q}' or fullText contains '{escaped_q}'"
            results = service.files().list(
                q=q_str,
                pageSize=max(1, int(limit)),
                fields="files(id, name, mimeType, modifiedTime, size, webViewLink)"
            ).execute()
            files = results.get("files", [])
            logger.info("Google Drive search found %d files for query.", len(files))
            return WorkspaceList(files, live=True, demo=False, ok=True, status=STATUS_LIVE)
        except Exception as e:
            logger.error("Google Drive API error: %s", type(e).__name__)
            return api_error_list("Google Drive", e, operation="search")

    if not is_demo_enabled():
        return disconnected_list("Google Drive", action="search files")

    q_lower = clean_query.lower()
    matches = [
        dict(f, live=False, demo=True) for f in _mock_drive_files
        if q_lower in f["name"].lower() or q_lower in f.get("content", "").lower()
    ]
    logger.info("[Demo Mode] Drive search matched %d files.", len(matches))
    return demo_list("Google Drive", matches[:max(1, int(limit))])


def read_drive_file(file_id: str) -> Dict[str, Any]:
    """Retrieves file metadata and content snippet by ID."""
    clean_id = str(file_id or "").strip()
    if not clean_id:
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice="Drive file_id is required.", error="Drive file_id is required.",
        )
    if is_cancelled():
        return cancelled_result("Google Drive", "read")

    start_gen = get_auth_generation()
    service = get_google_service("drive", "v3")
    if service is not None:
        try:
            metadata = service.files().get(fileId=clean_id, fields="id, name, mimeType, size").execute()
            if get_auth_generation() != start_gen:
                return workspace_result(
                    live=True, demo=False, ok=False, status="account_changed",
                    notice="Google authentication changed during Drive read; discarding response.",
                    error="account_changed", id=clean_id, content="",
                )
            mime = metadata.get("mimeType", "")
            content = ""
            if "google-apps.document" in mime:
                export = service.files().export(fileId=clean_id, mimeType="text/plain").execute()
                content = export.decode("utf-8", errors="replace") if isinstance(export, bytes) else str(export)
            elif "google-apps.spreadsheet" in mime:
                export = service.files().export(fileId=clean_id, mimeType="text/csv").execute()
                content = export.decode("utf-8", errors="replace") if isinstance(export, bytes) else str(export)
            elif "google-apps.presentation" in mime:
                export = service.files().export(fileId=clean_id, mimeType="text/plain").execute()
                content = export.decode("utf-8", errors="replace") if isinstance(export, bytes) else str(export)
            elif "google-apps.folder" in mime:
                content = f"Google Drive Folder: {metadata.get('name', 'Untitled Folder')}"
            elif "google-apps." in mime:
                content = f"Google Workspace item: {metadata.get('name', 'Untitled')} ({mime})"
            else:
                try:
                    from googleapiclient.http import MediaIoBaseDownload
                    req = service.files().get_media(fileId=clean_id)
                    fh = io.BytesIO()
                    downloader = MediaIoBaseDownload(fh, req)
                    done = False
                    while not done:
                        if is_cancelled():
                            return cancelled_result("Google Drive", "download")
                        if get_auth_generation() != start_gen:
                            return workspace_result(
                                live=True, demo=False, ok=False, status="account_changed",
                                notice="Google authentication changed during Drive download; discarding response.",
                                error="account_changed", id=clean_id, content="",
                            )
                        _, done = downloader.next_chunk()
                    fh.seek(0)
                    content = fh.read().decode("utf-8", errors="replace")[:4000]
                except Exception as dl_err:
                    logger.debug("Media download failed for %s (%s)", clean_id, type(dl_err).__name__)
                    return api_error_result("Google Drive", dl_err, operation="download")

            if get_auth_generation() != start_gen:
                return workspace_result(
                    live=True, demo=False, ok=False, status="account_changed",
                    notice="Google authentication changed during Drive read; discarding response.",
                    error="account_changed", id=clean_id, content="",
                )
            metadata = dict(metadata)
            metadata["content"] = content
            metadata["auth_generation"] = start_gen
            return workspace_result(live=True, demo=False, ok=True, status=STATUS_LIVE, **metadata)
        except Exception as e:
            logger.error("Failed to read Drive file %s: %s", clean_id, type(e).__name__)
            return api_error_result("Google Drive", e, operation="read")

    if not is_demo_enabled():
        return disconnected_result("Google Drive", action="read files")

    for f in _mock_drive_files:
        if f["id"] == clean_id:
            return demo_dict("Google Drive", f"Example file '{f['name']}'.", **dict(f))
    return workspace_result(
        live=False,
        demo=True,
        ok=False,
        status="not_found",
        notice=f"[Demo Mode] File '{clean_id}' not found in demo fixtures.",
        error=f"File '{clean_id}' not found in demo fixtures.",
        id=clean_id,
        name="Unknown File",
        content="",
    )


def upload_drive_file(name: str, content: str, mime_type: str = "text/plain") -> Dict[str, Any]:
    """Uploads a new file to Google Drive."""
    clean_name = str(name or "").strip()
    if not clean_name:
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice="File name is required for Drive upload.",
            error="File name is required for Drive upload.",
        )
    if is_cancelled():
        return cancelled_result("Google Drive", "upload")

    start_gen = get_auth_generation()
    service = get_google_service("drive", "v3")
    if service is not None:
        try:
            from googleapiclient.http import MediaInMemoryUpload
            file_metadata = {"name": clean_name}
            media = MediaInMemoryUpload(str(content or "").encode("utf-8"), mimetype=mime_type)
            file = service.files().create(body=file_metadata, media_body=media, fields="id, name, webViewLink").execute()
            logger.info("Uploaded file to Google Drive: %s (ID: %s)", clean_name, file.get("id"))
            if get_auth_generation() != start_gen:
                return workspace_result(
                    live=True,
                    demo=False,
                    ok=False,
                    status="account_changed",
                    uncertain=True,
                    notice=f"Upload dispatched for '{clean_name}' (ID: {file.get('id')}), but auth state changed before completion. Do not retry automatically.",
                    **dict(file),
                )
            return workspace_result(
                live=True,
                demo=False,
                ok=True,
                status="created",
                notice=f"Uploaded '{clean_name}' to Google Drive (ID: {file.get('id')}).",
                auth_generation=start_gen,
                **dict(file),
            )
        except Exception as e:
            logger.error("Failed to upload to Google Drive: %s", type(e).__name__)
            return api_error_result("Google Drive", e, operation="upload", uncertain=isinstance(e, TimeoutError))

    if not is_demo_enabled():
        return disconnected_result("Google Drive", action="upload files")

    new_id = f"mock_{uuid.uuid4().hex[:8]}"
    entry = {
        "id": new_id,
        "name": clean_name,
        "mimeType": mime_type,
        "modifiedTime": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "size": str(len(str(content or ""))),
        "content": str(content or ""),
    }
    _mock_drive_files.append(entry)
    logger.info("[Demo Mode] Created Drive file: %s (ID: %s)", clean_name, new_id)
    return demo_dict(
        "Google Drive",
        f"Simulated upload of '{clean_name}' (ID: {new_id}); nothing uploaded to Google.",
        **dict(entry),
    )


def list_drive_files(limit: int = 10) -> WorkspaceList:
    """Lists most recent files in Google Drive."""
    if is_cancelled():
        env = cancelled_result("Google Drive", "list")
        return WorkspaceList((), live=False, demo=False, ok=False, status=env["status"], notice=env["notice"], error=env["error"])

    start_gen = get_auth_generation()
    service = get_google_service("drive", "v3")
    if service is not None:
        try:
            results = service.files().list(
                pageSize=max(1, int(limit)),
                fields="nextPageToken, files(id, name, mimeType, modifiedTime, size, webViewLink)"
            ).execute()
            if get_auth_generation() != start_gen:
                return WorkspaceList(
                    (), live=True, demo=False, ok=False, status="account_changed",
                    notice="Google authentication changed during Drive listing; discarding response.",
                    error="account_changed",
                )
            items = results.get("files", [])
            next_token = str(results.get("nextPageToken") or "")
            wl = WorkspaceList(items, live=True, demo=False, ok=True, status=STATUS_LIVE)
            wl.auth_generation = start_gen
            wl.next_page_token = next_token
            wl.truncated = bool(next_token)
            return wl
        except Exception as e:
            logger.error("Drive list error: %s", type(e).__name__)
            return api_error_list("Google Drive", e, operation="list")

    if not is_demo_enabled():
        return disconnected_list("Google Drive", action="list files")

    return demo_list("Google Drive", [dict(f, live=False, demo=True) for f in _mock_drive_files[:max(1, int(limit))]])
