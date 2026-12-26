"""Optional, lazy Kokoro ONNX synthesis. No downloads or playback."""
from functools import lru_cache
import os
from pathlib import Path

from assistant.delivery import PROFILES, profile

STOCK = ("af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "bf_emma")
BLENDS = {
    "alina_a": (80, 20, 0, 0),
    "alina_b": (70, 0, 30, 0),
    "alina_c": (85, 0, 0, 15),
    "alina_d": (60, 25, 15, 0),
    "alina_e": (90, 10, 0, 0),
}
VOICES = STOCK + tuple(BLENDS)


@lru_cache(maxsize=1)
def load(pack):
    from kokoro_onnx import Kokoro
    root = Path(pack)
    if not (root / "kokoro-v1.0.int8.onnx").is_file() or not (root / "voices-v1.0.bin").is_file():
        raise FileNotFoundError(f"Incomplete Kokoro voice pack at {root}")
    return Kokoro(str(root / "kokoro-v1.0.int8.onnx"), str(root / "voices-v1.0.bin"))


def style(model, voice):
    """Interpolate corresponding length rows, preserving Kokoro's native scale."""
    if voice in STOCK:
        return voice
    import numpy as np
    weights = BLENDS[voice]
    rows = [model.get_voice_style(name) for name, weight in zip(STOCK, weights) if weight]
    if any(row.shape != rows[0].shape or row.ndim != 3 or row.shape[1:] != (1, 256)
           or not np.isfinite(row).all() for row in rows):
        raise ValueError("Incompatible Kokoro styles")
    return np.average(rows, axis=0, weights=[w for w in weights if w]).astype(np.float32)


def synthesize(text, output, voice, rate=170, volume=1.0, *, adaptive=False):
    if voice not in VOICES:
        raise ValueError("Unknown voice")
    pack = os.environ.get("ALINA_VOICE_PACK", "").strip()
    if not pack:
        raise FileNotFoundError("ALINA_VOICE_PACK is not configured")
    import numpy as np
    import soundfile
    model = load(pack)
    speed = rate / 170
    options = {}
    if adaptive:
        delivery = PROFILES[profile(text)]
        speed *= delivery.rate
        options.update(sentence_pause=delivery.sentence, clause_pause=delivery.clause)
    samples, hz = model.create(text, voice=style(model, voice), speed=max(0.6, min(1.6, speed)),
                               lang="en-gb" if voice.startswith("bf_") else "en-us", **options)
    if not samples.size or not np.isfinite(samples).all():
        raise ValueError("Invalid Kokoro audio")
    if adaptive:
        # Attenuate only when needed. Keep native sample rate and dynamics.
        volume = min(volume, .97 / max(float(np.max(np.abs(samples))), .01))
    soundfile.write(output, samples * volume, hz, subtype="PCM_16")
    return len(samples) / hz
