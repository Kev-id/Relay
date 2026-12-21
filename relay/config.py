"""界面状态与用户自定义流程模板，保存在 .relay 目录，不进入版本库。"""

import json
import re
import time
from pathlib import Path
from tempfile import mkstemp

from . import ROOT
from .core.blueprint import Blueprint


def data_dir() -> Path:
    path = ROOT / ".relay"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read(name: str, default):
    path = data_dir() / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(name: str, data) -> Path:
    path = data_dir() / name
    # 每次写入独立临时文件，避免界面与后台操作共用同名临时路径。
    handle, name = mkstemp(dir=path.parent, suffix=".tmp")
    temp = Path(name)
    try:
        with open(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        # Windows 上索引或扫描可能暂时占用目标，仍采用原子替换。
        for retry in range(4):
            try:
                temp.replace(path)
                break
            except PermissionError as exc:
                if retry == 3 or getattr(exc, "winerror", None) not in (5, 32):
                    raise
                time.sleep(0.01 * (2**retry))
    finally:
        temp.unlink(missing_ok=True)
    return path


def load_drafts() -> dict:
    values = _read("drafts.json", {})
    return values if isinstance(values, dict) else {}


def save_drafts(values: dict):
    _write("drafts.json", values)


def cached_models(key: str) -> list[str]:
    cache = _read("model_lists.json", {})
    ids = cache.get(key) if isinstance(cache, dict) else None
    return ids if isinstance(ids, list) else []


def cache_models(key: str, names: list[str]):
    cache = _read("model_lists.json", {})
    if not isinstance(cache, dict):
        cache = {}
    cache[key] = names
    _write("model_lists.json", cache)


def load_state() -> dict:
    state = _read("ui.json", {})
    return state if isinstance(state, dict) else {}


def save_state(state: dict):
    _write("ui.json", state)


DEFAULT_PREFS = {"font_scale": 1.0, "line_height": 145}


def load_bookmarks() -> list[dict]:
    """收藏与灵感收集，独立存储。损坏时静默回退为空列表。"""
    entries = _read("bookmarks.json", [])
    if not isinstance(entries, list):
        return []
    return [
        entry
        for entry in entries
        if isinstance(entry, dict) and str(entry.get("text", "")).strip()
    ]


def save_bookmarks(entries: list[dict]):
    _write("bookmarks.json", entries)


def load_prompt_history() -> list[str]:
    entries = _read("prompt_history.json", [])
    if not isinstance(entries, list):
        return []
    return [str(entry) for entry in entries if str(entry).strip()]


def save_prompt_history(entries: list[str]):
    _write("prompt_history.json", entries)


def load_prompts() -> list[dict]:
    entries = _read("prompts.json", [])
    if not isinstance(entries, list):
        return []
    return [
        entry
        for entry in entries
        if isinstance(entry, dict) and str(entry.get("text", "")).strip()
    ]


def save_prompts(entries: list[dict]):
    _write("prompts.json", entries)


def load_prefs() -> dict:
    """外观偏好，独立于 ui.json，可安全重置。"""
    prefs = _read("prefs.json", {})
    result = dict(DEFAULT_PREFS)
    if not isinstance(prefs, dict):
        return result
    if isinstance(prefs.get("font_scale"), (int, float)) and 0.8 <= prefs["font_scale"] <= 1.4:
        result["font_scale"] = float(prefs["font_scale"])
    if isinstance(prefs.get("line_height"), int) and 110 <= prefs["line_height"] <= 200:
        result["line_height"] = prefs["line_height"]
    return result


def save_prefs(prefs: dict):
    _write("prefs.json", prefs)


def preset_dir() -> Path:
    path = data_dir() / "presets"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _preset_file(name: str) -> Path:
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).strip(" .") or "flow"
    return preset_dir() / (safe[:48] + ".json")


def list_presets() -> list[Blueprint]:
    result = []
    for path in sorted(preset_dir().glob("*.json")):
        try:
            result.append(Blueprint.model_validate_json(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return result


def preset_exists(name: str) -> bool:
    return _preset_file(name).exists()


def save_preset(blueprint: Blueprint) -> Path:
    file = _preset_file(blueprint.name)
    if file.exists():
        # 文件名经过 Windows 路径字符替换，两个不同名称可能映射到同一个文件。
        previous = Blueprint.model_validate_json(file.read_bytes())
        if previous.name != blueprint.name:
            raise ValueError("模板文件名与其他模板冲突，请更改名称")
    return _write(str(file.relative_to(data_dir())), blueprint.model_dump())


def delete_preset(name: str) -> bool:
    path = _preset_file(name)
    if path.exists():
        if Blueprint.model_validate_json(path.read_bytes()).name != name:
            return False
        path.unlink()
        return True
    return False
