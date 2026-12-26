"""Update Relay's project version and the executable name in both Windows scripts."""

import argparse
import re
import tomllib
from pathlib import Path


def _references(version: str) -> dict[str, str]:
    executable = f"Relay-{version.rsplit('.', 1)[0]}.exe"
    return {
        "pyproject.toml": f'version = "{version}"',
        "start-relay.cmd": f'set "RELAY_EXE={executable}"',
        "build-exe.cmd": f"echo Built dist\\{executable}",
    }


def bump_version(root: Path, version: str) -> None:
    parts = version.split(".")
    if len(parts) != 3 or not all(re.fullmatch(r"0|[1-9][0-9]*", part) for part in parts):
        raise ValueError("Expected MAJOR.MINOR.PATCH without leading zeros")

    with (root / "pyproject.toml").open("rb") as file:
        current = tomllib.load(file).get("project", {}).get("version")
    if not isinstance(current, str):
        raise ValueError("Missing project version in pyproject.toml")
    targets = _references(version)
    changes = {}
    for name, old in _references(current).items():
        path = root / name
        # Validate every marker before writing and preserve the scripts' CRLF endings.
        lines = path.read_bytes().splitlines(keepends=True)
        matches = [i for i, line in enumerate(lines) if line.rstrip(b"\r\n") == old.encode()]
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one version line in {name}")
        if old != targets[name]:
            index = matches[0]
            lines[index] = lines[index].replace(old.encode(), targets[name].encode())
            changes[path] = b"".join(lines)
    for path, data in changes.items():
        path.write_bytes(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", metavar="MAJOR.MINOR.PATCH")
    args = parser.parse_args()
    try:
        bump_version(Path(__file__).resolve().parents[1], args.version)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("Run `uv lock --offline` next, then review RELEASE.md and CHANGELOG.md.")


if __name__ == "__main__":
    main()
