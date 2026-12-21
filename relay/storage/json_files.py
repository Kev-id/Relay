"""同目录临时文件和原子替换，适应 Windows 短暂的文件锁。"""

import json
import time
from pathlib import Path
from tempfile import mkstemp


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> Path:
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
