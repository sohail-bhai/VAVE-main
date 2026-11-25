import logging
logger = logging.getLogger(__name__)

import keyboard
from assistant.speech import interrupt_speech

_listener_started = False

def setup_point_at_hotkey(callback):
    """Ctrl+Shift+T: point at part of the screen and ask about it."""
    try:
        keyboard.add_hotkey('ctrl+shift+t', callback)
        logger.info("[TEJAS] Point-and-ask Hotkey (Ctrl+Shift+T) registered.")
    except Exception as e:
        logger.info(f"[TEJAS] Could not register point-and-ask hotkey: {e}")


def setup_presence_hotkey(callback):
    """Ctrl+Shift+H shows or hides the desktop presence pill."""
    try:
        keyboard.add_hotkey('ctrl+shift+h', callback)
        logger.info("[TEJAS] Presence Hotkey (Ctrl+Shift+H) registered.")
    except Exception as e:
        logger.info(f"[TEJAS] Could not register presence hotkey: {e}")


def setup_guidance_hotkey(callback):
    """Ctrl+Shift+G: the next step of a running walkthrough."""
    try:
        keyboard.add_hotkey('ctrl+shift+g', callback)
        logger.info("[TEJAS] Guidance Hotkey (Ctrl+Shift+G) registered.")
    except Exception as e:
        logger.info(f"[TEJAS] Could not register guidance hotkey: {e}")


def setup_push_to_talk(callback):
    """Push-to-talk: press the hotkey from any app, say one command.

    One press = one listen->process cycle, independent of the continuous
    loop. The controller's audio lock makes the press a no-op while the
    loop is already listening, so the two can never fight over the
    microphone. The key combination comes from the
    `push_to_talk_hotkey` setting.
    """
    from assistant.config import get_setting
    combo = str(get_setting("push_to_talk_hotkey", "ctrl+alt+space")
                ).strip().lower()
    if not combo:
        logger.info("[TEJAS] Push-to-talk hotkey disabled by config.")
        return
    try:
        keyboard.add_hotkey(combo, callback)
        logger.info(f"[TEJAS] Push-to-talk hotkey ({combo}) registered.")
    except Exception as e:
        logger.info(f"[TEJAS] Could not register push-to-talk hotkey: {e}")


def setup_interrupter():
    global _listener_started
    if not _listener_started:
        try:
            keyboard.add_hotkey('ctrl+shift+space', interrupt_speech)
            
            def trigger_kill_switch():
                from assistant.safety_stop import hard_stop
                hard_stop(source="hotkey")
                logger.info("[TEJAS] HARD STOP & KILL SWITCH ACTIVATED VIA HOTKEY")
                
            keyboard.add_hotkey('ctrl+alt+shift+k', trigger_kill_switch)
            
            _listener_started = True
            logger.info("[TEJAS] Interrupter Hotkey (Ctrl+Shift+Space) registered.")
            logger.info("[TEJAS] Kill Switch Hotkey (Ctrl+Alt+Shift+K) registered.")
        except Exception as e:
            logger.info(f"[TEJAS] Failed to register interrupter hotkey: {e}")
