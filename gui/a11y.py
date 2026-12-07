"""Keyboard and name affordances Tk cannot provide by itself.

Tk has no accessibility tree, so "accessible" here means concrete and
checkable: an icon-only control gets a name that shows on hover and on
keyboard focus, joins the Tab order, and fires with Enter or Space the
way a real button does. Nothing here reorders the dashboard; Tk's
creation order already gives a sane Tab path.
"""
from __future__ import annotations

import customtkinter as ctk
import logging

logger = logging.getLogger(__name__)
TOOLTIP_MS = 2200


def name_button(widget, label: str) -> None:
    """Give an icon-only control a name, focus and keyboard activation.

    Callers pass the words a screen reader or a keyboard user would need -
    "Voice input", "Send", "Close". The name shows as a small tooltip on
    hover and while focused, so a keyboard-only user is never staring at
    an unlabelled circle.
    """
    widget._a11y_name = str(label)
    try:
        widget.configure(cursor="hand2")
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)

    # Enter and Space must work like a click, the way a focused button is
    # expected to behave everywhere else.
    def _activate(_event=None):
        try:
            widget.invoke()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        return "break"

    for sequence in ("<Return>", "<space>"):
        try:
            widget.bind(sequence, _activate)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    # Join the Tab order: the internal canvas normally refuses focus.
    try:
        canvas = getattr(widget, "_canvas", None)
        if canvas is not None:
            canvas.configure(takefocus=True)
            canvas.bind("<Return>", _activate)
            canvas.bind("<space>", _activate)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)

    widget.bind("<Enter>", lambda _e: _show_tooltip(widget))
    widget.bind("<Leave>", lambda _e: _hide_tooltip())
    widget.bind("<FocusIn>", lambda _e: _show_tooltip(widget))
    widget.bind("<FocusOut>", lambda _e: _hide_tooltip())
    widget.bind("<Unmap>", lambda _e: _hide_tooltip())
    # A widget can be destroyed while its tooltip is on screen (a page
    # re-render under the pointer); without this the tooltip outlives it.
    widget.bind("<Destroy>", lambda _e: _hide_tooltip())


def _show_tooltip(widget):
    """One small labelled window under the control; never steals focus."""
    _hide_tooltip()
    try:
        name = widget._a11y_name
    except AttributeError:
        return
    if not name:
        return
    try:
        x = widget.winfo_rootx()
        y = widget.winfo_rooty() + widget.winfo_height() + 4
    except Exception:
        return
    tip = ctk.CTkToplevel(widget)
    tip.overrideredirect(True)
    tip.attributes("-topmost", True)
    tip.geometry(f"+{x}+{y}")
    ctk.CTkLabel(tip, text=name, font=ctk.CTkFont(size=11),
                 fg_color=("#241C14", "#241C14"),
                 text_color=("#FFFFFF", "#FFFFFF"),
                 corner_radius=6, padx=8, pady=4).pack()
    _show_tooltip.current = tip

    def expire():
        tip._expire_id = None
        if _show_tooltip.current is tip:
            _hide_tooltip()

    tip._expire_id = tip.after(TOOLTIP_MS, expire)


def _hide_tooltip(_event=None):
    tip = getattr(_show_tooltip, "current", None)
    if tip is not None:
        _show_tooltip.current = None
        try:
            job = getattr(tip, "_expire_id", None)
            if job is not None:
                tip.after_cancel(job)
        except Exception:
            logger.debug("Tooltip timer already ended", exc_info=True)
        finally:
            try:
                tip.destroy()
            except Exception:
                logger.debug("Tooltip already closed", exc_info=True)
