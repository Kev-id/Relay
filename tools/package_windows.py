"""按明确的文件清单生成 Windows 离线包，不打包用户目录与本地配置。"""

import hashlib
import re
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def release_files(version: str) -> tuple[str, ...]:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("需要完整的三段式版本号")
    series = ".".join(version.split(".")[:2])
    return (
        f"dist/Relay-{series}.exe",
        "start-relay.cmd",
        "README.md",
        "README.zh-CN.md",
        "HANDOFF.md",
        "CONTRIBUTING.md",
        "THIRD_PARTY.md",
        "NOTICE",
        "LICENSE",
        "relay/static/icons/LICENSE",
        "docs/guide.md",
        "docs/guide.zh-CN.md",
        "docs/validation.md",
        "docs/screenshots/relay.gif",
        "docs/screenshots/start.png",
        "docs/screenshots/team.png",
        "docs/screenshots/project.png",
        "docs/screenshots/agents.png",
        "docs/screenshots/workflow.png",
        "docs/screenshots/delegate.png",
        "licenses/annotated-types.txt",
        "licenses/defusedxml.txt",
        "licenses/et_xmlfile.txt",
        "licenses/GPL-3.0-only.txt",
        "licenses/LGPL-3.0-only.txt",
        "licenses/openpyxl.txt",
        "licenses/pydantic.txt",
        "licenses/pydantic_core.txt",
        "licenses/Pygments.txt",
        "licenses/pyinstaller.txt",
        "licenses/pypdf.txt",
        "licenses/Python.txt",
        "licenses/typing-inspection.txt",
        "licenses/typing_extensions.txt",
    )


def package(root: Path) -> Path:
    version = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    files = release_files(version)
    for name in files:
        path = root / name
        if (
            not path.is_file()
            or path.is_symlink()
            or not path.resolve().is_relative_to(root.resolve())
        ):
            raise ValueError(f"缺少发布文件或路径异常 · {name}")
    target = root / f"Relay-{version}-win64.zip"
    with ZipFile(target, "x", compression=ZIP_DEFLATED, compresslevel=3) as archive:
        for name in files:
            archive.write(root / name, name)
    with ZipFile(target) as archive:
        if archive.testzip() or set(archive.namelist()) != set(files):
            raise ValueError("发布包校验失败")
    return target


if __name__ == "__main__":
    path = package(ROOT)
    with path.open("rb") as source:
        print(path.name, hashlib.file_digest(source, "sha256").hexdigest())
