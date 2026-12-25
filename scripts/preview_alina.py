"""Run as python -m scripts.preview_alina OUTPUT_FOLDER. Never plays audio."""
import argparse
import csv
import os
from pathlib import Path
import time

from assistant.local_voice import STOCK as VOICES, load, synthesize

SAMPLES = {
    "greeting": "Hey {name}, I'm Alina. Everything's ready. What are we working on today?",
    "playful": "Another feature? Interesting. I thought we were supposed to be fixing bugs today.",
    "technical": "Dynamic programming works by breaking a problem into smaller overlapping subproblems and reusing their solutions.",
    "casual": "Okay, tell me what happened. Let's figure this out together.",
    "notification": "Your build finished successfully. All the tests passed.",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--name", default="there")
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    import psutil
    process = psutil.Process()
    load(os.environ["ALINA_VOICE_PACK"])
    print("Model load seconds", time.perf_counter() - started, flush=True)
    with (args.folder / "metrics.csv").open("w", newline="") as stream:
        rows = csv.writer(stream)
        rows.writerow(["file", "wall_s", "cpu_s", "audio_s", "rss_mib"])
        for voice in VOICES:
            for label, template in SAMPLES.items():
                output = args.folder / f"{voice}_{label}.wav"
                start, cpu = time.perf_counter(), time.process_time()
                duration = synthesize(template.format(name=args.name), output, voice)
                rows.writerow([output.name, time.perf_counter() - start, time.process_time() - cpu,
                               duration, process.memory_info().rss / 2**20])
                stream.flush()


if __name__ == "__main__":
    main()
