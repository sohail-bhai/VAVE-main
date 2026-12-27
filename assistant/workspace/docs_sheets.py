"""Google Docs and Google Sheets Gateway Engine.

Allows creating documents, appending summaries, reading sheets tables,
and exporting reports directly to Google Workspace.

WP-3F.1 / DEF-04 contract:
- Live API failures NEVER fall back to example data.
- Disconnected Docs/Sheets return explicit ``not_configured``/``needs_auth``/``auth_expired``
  unless ``demo_commands_enabled`` is explicitly ``True``.
- Partial creation (doc created, content insert failed) reports ``status="partial", ok=False``.
"""

import logging
import uuid
from typing import Any, Dict, List

from assistant.workspace.auth import get_google_service
from assistant.workspace.result import (
    STATUS_LIVE,
    STATUS_PARTIAL,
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

_mock_docs: Dict[str, Dict[str, Any]] = {}
_mock_sheets: Dict[str, List[List[Any]]] = {
    "mock_sheet_001": [
        ["Task Name", "Status", "Assigned Helper", "Duration (s)"],
        ["Analyze Dependencies", "Completed", "Coding Helper", 12.4],
        ["Run Test Suite", "Completed", "Testing Helper", 8.2],
        ["Deploy to Cloud Run", "Pending Approval", "DevOps Helper", 0.0]
    ]
}


def create_google_doc(title: str, content: str = "") -> Dict[str, Any]:
    """Creates a new Google Doc with optional initial content."""
    clean_title = str(title or "").strip()
    if not clean_title:
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice="Document title is required.", error="Document title is required.",
        )
    if is_cancelled():
        return cancelled_result("Google Docs", "create")

    service_docs = get_google_service("docs", "v1")
    if service_docs is not None:
        doc_id = None
        try:
            body = {"title": clean_title}
            doc = service_docs.documents().create(body=body).execute()
            doc_id = doc.get("documentId")
            logger.info("Created Google Doc: '%s' (ID: %s)", clean_title, doc_id)

            if content and doc_id:
                try:
                    requests = [{
                        "insertText": {
                            "location": {"index": 1},
                            "text": content,
                        }
                    }]
                    service_docs.documents().batchUpdate(documentId=doc_id, body={"requests": requests}).execute()
                except Exception as write_err:
                    err = api_error_result("Google Docs", write_err, operation="insert content")
                    return workspace_result(
                        live=True,
                        demo=False,
                        ok=False,
                        partial=True,
                        status=STATUS_PARTIAL,
                        notice=f"Created blank Google Doc '{clean_title}' (ID: {doc_id}), but inserting content failed: {err['error']}",
                        error=err["error"],
                        documentId=doc_id,
                        title=clean_title,
                    )

            return workspace_result(
                live=True,
                demo=False,
                ok=True,
                status="created",
                notice=f"Created Google Doc '{clean_title}' (ID: {doc_id}).",
                **dict(doc),
            )
        except Exception as e:
            logger.error("Failed to create Google Doc: %s", type(e).__name__)
            return api_error_result("Google Docs", e, operation="create", uncertain=isinstance(e, TimeoutError))

    if not is_demo_enabled():
        return disconnected_result("Google Docs", action="create documents")

    doc_id = f"doc_{uuid.uuid4().hex[:8]}"
    _mock_docs[doc_id] = {
        "documentId": doc_id,
        "title": clean_title,
        "content": content,
        "webViewLink": "",
        "verified": False,
    }
    logger.info("[Demo Mode] Simulated Google Doc '%s' (ID: %s)", clean_title, doc_id)
    return demo_dict(
        "Google Docs",
        f"Simulated document '{clean_title}' (ID: {doc_id}); nothing created in Google Docs.",
        **dict(_mock_docs[doc_id]),
    )


def append_to_google_doc(document_id: str, text: str) -> Dict[str, Any]:
    """Appends text to an existing Google Doc."""
    clean_id = str(document_id or "").strip()
    if not clean_id:
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice="Document ID is required.", error="Document ID is required.",
        )
    if is_cancelled():
        return cancelled_result("Google Docs", "append")

    service_docs = get_google_service("docs", "v1")
    if service_docs is not None:
        try:
            doc = service_docs.documents().get(documentId=clean_id).execute()
            content_list = doc.get("body", {}).get("content", [])
            end_index = content_list[-1].get("endIndex", 1) - 1 if content_list else 1

            requests = [{
                "insertText": {
                    "location": {"index": max(1, end_index)},
                    "text": "\n" + str(text or ""),
                }
            }]
            service_docs.documents().batchUpdate(documentId=clean_id, body={"requests": requests}).execute()
            return workspace_result(
                live=True, demo=False, ok=True, status="appended",
                notice=f"Appended text to Google Doc '{clean_id}'.",
                documentId=clean_id,
            )
        except Exception as e:
            logger.error("Failed to append to Google Doc %s: %s", clean_id, type(e).__name__)
            return api_error_result("Google Docs", e, operation="append", uncertain=isinstance(e, TimeoutError))

    if not is_demo_enabled():
        return disconnected_result("Google Docs", action="append to documents")

    if clean_id in _mock_docs:
        _mock_docs[clean_id]["content"] += "\n" + str(text or "")
        logger.info("[Demo Mode] Appended text to simulated Doc %s", clean_id)
        return demo_dict(
            "Google Docs",
            f"Simulated append to Doc '{clean_id}'; nothing changed in Google Docs.",
            documentId=clean_id,
        )
    return workspace_result(
        live=False, demo=True, ok=False, status="error",
        notice=f"[Demo Mode] Simulated Doc '{clean_id}' not found.",
        error=f"Demo document '{clean_id}' not found.",
        documentId=clean_id,
    )


def read_google_sheet(spreadsheet_id: str, range_name: str = "Sheet1!A1:Z100") -> WorkspaceList:
    """Reads rows of data from a Google Sheet."""
    clean_id = str(spreadsheet_id or "").strip()
    if not clean_id:
        return WorkspaceList(
            (), live=False, demo=False, ok=False, status="error",
            notice="Spreadsheet ID is required.", error="Spreadsheet ID is required.",
        )
    if is_cancelled():
        env = cancelled_result("Google Sheets", "read")
        return WorkspaceList((), live=False, demo=False, ok=False, status=env["status"], notice=env["notice"], error=env["error"])

    service_sheets = get_google_service("sheets", "v4")
    if service_sheets is not None:
        try:
            result = service_sheets.spreadsheets().values().get(
                spreadsheetId=clean_id, range=range_name
            ).execute()
            return WorkspaceList(result.get("values", []), live=True, demo=False, ok=True, status=STATUS_LIVE)
        except Exception as e:
            logger.error("Failed to read Google Sheet %s: %s", clean_id, type(e).__name__)
            return api_error_list("Google Sheets", e, operation="read")

    if not is_demo_enabled():
        return disconnected_list("Google Sheets", action="read spreadsheets")

    rows = _mock_sheets.get(clean_id, [["Header 1", "Header 2"], ["Data A", "Data B"]])
    return demo_list("Google Sheets", [list(r) for r in rows])


def append_to_google_sheet(spreadsheet_id: str, rows: Any, range_name: str = "Sheet1!A1") -> Dict[str, Any]:
    """Appends one or more rows to a Google Sheet."""
    clean_id = str(spreadsheet_id or "").strip()
    if not clean_id:
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice="Spreadsheet ID is required.", error="Spreadsheet ID is required.",
        )
    if not isinstance(rows, list):
        rows = [[rows]]
    elif rows and not isinstance(rows[0], (list, tuple)):
        rows = [rows]
    if is_cancelled():
        return cancelled_result("Google Sheets", "append")

    service_sheets = get_google_service("sheets", "v4")
    if service_sheets is not None:
        try:
            body = {"values": rows}
            service_sheets.spreadsheets().values().append(
                spreadsheetId=clean_id,
                range=range_name,
                valueInputOption="USER_ENTERED",
                body=body
            ).execute()
            logger.info("Appended %d row(s) to Google Sheet %s", len(rows), clean_id)
            return workspace_result(
                live=True, demo=False, ok=True, status="appended",
                notice=f"Appended {len(rows)} row(s) to Google Sheet '{clean_id}'.",
                spreadsheetId=clean_id,
                rows_appended=len(rows),
            )
        except Exception as e:
            logger.error("Failed to append to Google Sheet: %s", type(e).__name__)
            return api_error_result("Google Sheets", e, operation="append", uncertain=isinstance(e, TimeoutError))

    if not is_demo_enabled():
        return disconnected_result("Google Sheets", action="append to spreadsheets")

    if clean_id not in _mock_sheets:
        _mock_sheets[clean_id] = []
    _mock_sheets[clean_id].extend(rows)
    logger.info("[Demo Mode] Appended %d row(s) to simulated Sheet %s", len(rows), clean_id)
    return demo_dict(
        "Google Sheets",
        f"Simulated appending {len(rows)} row(s) to Sheet '{clean_id}'; nothing changed in Google Sheets.",
        spreadsheetId=clean_id,
        rows_appended=len(rows),
    )
