"""常用提示词与输入历史：独立的 JSON 存储。"""

import time
import uuid

from . import config

HISTORY_MAX = 50
LIBRARY_MAX = 200


def history() -> list[str]:
    return config.load_prompt_history()


def remember(text: str):
    entries = config.load_prompt_history()
    if text in entries:
        entries.remove(text)
    entries.insert(0, text)
    config.save_prompt_history(entries[:HISTORY_MAX])


def library() -> list[dict]:
    return config.load_prompts()


def add_prompt(title: str, text: str, category: str = "") -> dict:
    entry = {
        "id": uuid.uuid4().hex,
        "title": title.strip()[:60] or text.strip()[:60],
        "text": text,
        "category": category.strip()[:20],
        "created": time.time(),
    }
    entries = library()
    entries.insert(0, entry)
    config.save_prompts(entries[:LIBRARY_MAX])
    return entry


def remove_prompt(prompt_id: str) -> bool:
    entries = library()
    kept = [entry for entry in entries if entry.get("id") != prompt_id]
    if len(kept) == len(entries):
        return False
    config.save_prompts(kept)
    return True
