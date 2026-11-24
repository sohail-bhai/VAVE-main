"""A single health score, built from checks that already exist.

The doctor says what is broken; the task journal says how work has been going.
A score is a summary of those two, never a new probe of its own. Every point
lost can be explained, and a perfect score is only possible when the doctor
found nothing wrong and recent work actually succeeded.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional

LABELS = (
    (90, "Excellent"),
    (75, "Good"),
    (55, "Needs attention"),
    (0, "Poor"),
)


def label_for(score: int) -> str:
    for floor, label in LABELS:
        if score >= floor:
            return label
    return "Poor"


def score(doctor_results: Optional[Iterable[Dict[str, str]]] = None,
          failed_tasks: int = 0, total_tasks: int = 0) -> Dict[str, object]:
    """0-100, a plain label and the reasons points were lost."""
    value = 100
    reasons: List[str] = []

    results = list(doctor_results or [])
    failures = sum(1 for item in results if item.get("status") == "fail")
    warnings = sum(1 for item in results if item.get("status") == "warn")
    if failures:
        # A machine with many failed checks can reach 0; one failure is a
        # fifth of the score rather than a scratch.
        value -= min(80, failures * 20)
        reasons.append(f"{failures} check{'s' if failures != 1 else ''} failed")
    if warnings:
        value -= min(24, warnings * 4)
        reasons.append(f"{warnings} warning{'s' if warnings != 1 else ''}")

    failed = max(0, int(failed_tasks or 0))
    total = max(failed, int(total_tasks or 0))
    if total and failed:
        ratio = failed / total
        value -= min(20, int(round(ratio * 20)))
        reasons.append(f"{failed} of {total} recent tasks did not finish")

    value = max(0, min(100, value))
    return {
        "score": value,
        "label": label_for(value),
        "reasons": reasons,
        "checks": {"failed": failures, "warnings": warnings},
        "tasks": {"failed": failed, "total": total},
    }


def from_doctor(doctor_results, failed_tasks: int = 0,
                total_tasks: int = 0) -> Dict[str, object]:
    """Named alias so callers read clearly."""
    return score(doctor_results, failed_tasks, total_tasks)
