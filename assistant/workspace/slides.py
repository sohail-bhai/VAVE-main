"""Google Slides gateway engine.

Turns an outline - a title and a list of slides - into a real presentation.

WP-3F.1 / DEF-04 contract:
- Live API failures NEVER fall back to example data.
- Disconnected Slides returns explicit ``not_configured``/``needs_auth``/``auth_expired``
  unless ``demo_commands_enabled`` is explicitly ``True``.
- Partial creation (deck created, slide population failed) reports ``status="partial", ok=False``.
"""

import logging
import uuid
from typing import Any, Dict, List, Optional

from assistant.workspace.auth import get_google_service
from assistant.workspace.result import (
    STATUS_PARTIAL,
    api_error_result,
    cancelled_result,
    demo_dict,
    disconnected_result,
    is_cancelled,
    is_demo_enabled,
    workspace_result,
)

logger = logging.getLogger(__name__)

_mock_decks: Dict[str, Dict[str, Any]] = {}


def _normalise(slides: Optional[List[Any]]) -> List[Dict[str, Any]]:
    """Accept ["A", "B"] or [{"title": .., "bullets": [..]}] alike."""
    normalised = []
    for entry in slides or []:
        if isinstance(entry, dict):
            title = str(entry.get("title", "")).strip() or "Slide"
            bullets = entry.get("bullets") or entry.get("body") or []
            if isinstance(bullets, str):
                bullets = [line for line in bullets.splitlines() if line.strip()]
        else:
            title = str(entry).strip() or "Slide"
            bullets = []
        normalised.append({"title": title, "bullets": [str(b) for b in bullets]})
    return normalised


def create_google_slides(title: str, slides: Optional[List[Any]] = None) -> Dict[str, Any]:
    """Creates a presentation with a title slide plus one slide per entry."""
    clean_title = str(title or "").strip()
    if not clean_title:
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice="Presentation title is required.", error="Presentation title is required.",
        )
    if is_cancelled():
        return cancelled_result("Google Slides", "create")

    deck = _normalise(slides)
    service = get_google_service("slides", "v1")

    if service is not None:
        try:
            presentation = service.presentations().create(body={"title": clean_title}).execute()
            deck_id = presentation.get("presentationId")

            first_slide = (presentation.get("slides") or [{}])[0]
            requests: List[Dict[str, Any]] = []
            title_placeholder = _placeholder_id(first_slide, "CENTERED_TITLE") \
                or _placeholder_id(first_slide, "TITLE")
            if title_placeholder:
                requests.append({"insertText": {"objectId": title_placeholder, "text": clean_title}})

            for index, entry in enumerate(deck):
                slide_id = f"slide_{index}_{uuid.uuid4().hex[:6]}"
                requests.append({
                    "createSlide": {
                        "objectId": slide_id,
                        "slideLayoutReference": {"predefinedLayout": "TITLE_AND_BODY"},
                        "placeholderIdMappings": [
                            {"layoutPlaceholder": {"type": "TITLE", "index": 0},
                             "objectId": f"{slide_id}_title"},
                            {"layoutPlaceholder": {"type": "BODY", "index": 0},
                             "objectId": f"{slide_id}_body"},
                        ],
                    }
                })
                requests.append({"insertText": {"objectId": f"{slide_id}_title",
                                                "text": entry["title"]}})
                if entry["bullets"]:
                    requests.append({"insertText": {"objectId": f"{slide_id}_body",
                                                    "text": "\n".join(entry["bullets"])}})

            if requests and deck_id:
                try:
                    service.presentations().batchUpdate(
                        presentationId=deck_id, body={"requests": requests}).execute()
                except Exception as update_err:
                    err = api_error_result("Google Slides", update_err, operation="populate slides")
                    return workspace_result(
                        live=True,
                        demo=False,
                        ok=False,
                        partial=True,
                        status=STATUS_PARTIAL,
                        notice=f"Created blank Google Slides deck '{clean_title}' (ID: {deck_id}), but populating slides failed: {err['error']}",
                        error=err["error"],
                        presentationId=deck_id,
                        title=clean_title,
                        slides=1,
                    )

            logger.info("Created Google Slides deck '%s' (%s)", clean_title, deck_id)
            return workspace_result(
                live=True,
                demo=False,
                ok=True,
                status="created",
                notice=f"Created Google Slides deck '{clean_title}' (ID: {deck_id}).",
                presentationId=deck_id,
                title=clean_title,
                slides=len(deck) + 1,
                webViewLink=f"https://docs.google.com/presentation/d/{deck_id}/edit" if deck_id else "",
            )
        except Exception as error:
            logger.error("Failed to create Google Slides deck: %s", type(error).__name__)
            return api_error_result("Google Slides", error, operation="create", uncertain=isinstance(error, TimeoutError))

    if not is_demo_enabled():
        return disconnected_result("Google Slides", action="create presentations")

    deck_id = f"deck_{uuid.uuid4().hex[:8]}"
    _mock_decks[deck_id] = {
        "presentationId": deck_id,
        "title": clean_title,
        "slides": len(deck) + 1,
        "outline": deck,
        "webViewLink": "",
        "verified": False,
    }
    logger.info("[Demo Mode] Described Slides deck '%s' (%s)", clean_title, deck_id)
    return demo_dict(
        "Google Slides",
        f"Simulated presentation '{clean_title}' (ID: {deck_id}); nothing created in Google Slides.",
        **dict(_mock_decks[deck_id]),
    )


def _placeholder_id(slide: Dict[str, Any], kind: str) -> str:
    for element in slide.get("pageElements", []):
        placeholder = element.get("shape", {}).get("placeholder", {})
        if placeholder.get("type") == kind:
            return element.get("objectId", "")
    return ""
