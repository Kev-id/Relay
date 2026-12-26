"""Write JSON atomically using a temporary file in the destination directory.

Retry replacement when Windows briefly locks the destination.
"""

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
    # Use a separate temporary file for each UI or background write.
    handle, name = mkstemp(dir=path.parent, suffix=".tmp")
    temp = Path(name)
    try:
        with open(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        # Indexers and scanners on Windows can briefly lock the destination.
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
