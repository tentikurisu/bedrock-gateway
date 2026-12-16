"""A record of every policy decision the gateway made.

The hook runs inside the container, which cannot write to the host, so it
prints one line per decision and the host archives them afterwards. A record
never carries the key, the prompt or the message body.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

PREFIX = "AUDIT "


def decision_event(*, decision: str, project: str | None, alias: str, model: str | None, reason: str, status: int) -> dict:
    """One policy decision."""
    return {
        "ts": datetime.now(UTC).isoformat(),
        "decision": decision,
        "project": project or "",
        "alias": alias or "",
        "model": model or "",
        "reason": reason,
        "status": status,
    }


def format_event(event: dict) -> str:
    """The single line the gateway prints."""
    return PREFIX + json.dumps(event, ensure_ascii=False, sort_keys=True)


def parse_audit_lines(text: str) -> list[dict]:
    """The decisions found in a block of gateway log output."""
    events = []
    for line in text.splitlines():
        if not line.startswith(PREFIX):
            continue
        try:
            events.append(json.loads(line[len(PREFIX):]))
        except json.JSONDecodeError:
            continue
    return events


def append_events(path: Path, events: list[dict]) -> int:
    """Add decisions the archive does not already hold. Returns how many."""
    if not events:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = set()
    if path.exists():
        existing = {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}
    added = 0
    with path.open("a", encoding="utf-8") as handle:
        for event in events:
            line = json.dumps(event, ensure_ascii=False, sort_keys=True)
            if line in existing:
                continue
            existing.add(line)
            handle.write(line + "\n")
            added += 1
    return added


def summarize(events: list[dict]) -> str:
    """A short summary for the administrator."""
    allowed = sum(1 for event in events if event.get("decision") == "allow")
    projects = sorted({event.get("project", "") for event in events if event.get("project")})
    parts = [f"{allowed} allowed", f"{len(events) - allowed} refused"]
    if projects:
        parts.append("projects: " + ", ".join(projects))
    return "; ".join(parts)
