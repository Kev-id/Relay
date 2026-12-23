"""收藏与灵感收集：独立的 JSON 存储，不触碰运行快照与偏好。"""

import time
import uuid

from . import config

MAX_ENTRIES = 500


def load() -> list[dict]:
    return config.load_bookmarks()


def add(text: str, source: str = "", session: str = "") -> dict:
    entry = {
        "id": uuid.uuid4().hex,
        "text": text,
        "source": source or "Relay",
        "session": session,
        "created": time.time(),
    }
    entries = load()
    entries.insert(0, entry)
    config.save_bookmarks(entries[:MAX_ENTRIES])
    return entry


def remove(entry_id: str) -> bool:
    entries = load()
    kept = [entry for entry in entries if entry.get("id") != entry_id]
    if len(kept) == len(entries):
        return False
    config.save_bookmarks(kept)
    return True


def to_plain(entries: list[dict]) -> str:
    parts = []
    for entry in entries:
        text = str(entry.get("text", "")).strip()
        source = entry.get("source") or "Relay"
        parts.append(f"[From {source}]\n{text}")
    return "\n\n".join(parts)


def to_markdown(entries: list[dict]) -> str:
    lines = []
    for entry in entries:
        text = str(entry.get("text", "")).strip()
        source = entry.get("source") or "Relay"
        quoted = text.replace("\n", "\n> ")
        lines.append(f"> {quoted}")
        lines.append(f"  — From {source}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
