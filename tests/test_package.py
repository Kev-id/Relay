"""发布目录可以有用户会话与凭据，分发包只取已声明的文件。"""

import shutil
import subprocess
import sys
import tomllib
from zipfile import ZipFile

import pytest

from tools.bump_version import bump_version
from tools.package_windows import ROOT, package, release_files


def test_bump_version_updates_project_and_windows_scripts(tmp_path):
    (tmp_path / "pyproject.toml").write_bytes(b'[project]\nversion = "1.2.3"\n')
    launcher = tmp_path / "start-relay.cmd"
    build = tmp_path / "build-exe.cmd"
    launcher.write_bytes(b'@echo off\r\nset "RELAY_EXE=Relay-1.2.exe"\r\n')
    build.write_bytes(b"echo Built dist\\Relay-1.2.exe\r\n")

    bump_version(tmp_path, "2.10.0")
    bump_version(tmp_path, "2.10.1")

    assert (tmp_path / "pyproject.toml").read_bytes() == b'[project]\nversion = "2.10.1"\n'
    assert launcher.read_bytes() == b'@echo off\r\nset "RELAY_EXE=Relay-2.10.exe"\r\n'
    assert build.read_bytes() == b"echo Built dist\\Relay-2.10.exe\r\n"


@pytest.mark.parametrize("version", ["1.2", "v1.2.3", "1.2.3-beta", "1.02.3", "1.2.3\n"])
def test_bump_version_rejects_invalid_input(tmp_path, version):
    with pytest.raises(ValueError, match="MAJOR.MINOR.PATCH"):
        bump_version(tmp_path, version)


def test_bump_version_checks_all_targets_before_writing(tmp_path):
    names = ("pyproject.toml", "start-relay.cmd", "build-exe.cmd")
    for name in names:
        shutil.copyfile(ROOT / name, tmp_path / name)
    (tmp_path / "build-exe.cmd").write_bytes(b"@echo off\r\n")
    before = {name: (tmp_path / name).read_bytes() for name in names}

    with pytest.raises(ValueError, match="build-exe.cmd"):
        bump_version(tmp_path, "9.8.7")

    assert {name: (tmp_path / name).read_bytes() for name in names} == before


def test_private_data_and_older_binaries_are_not_distributed(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.2.3"')
    private = [
        "dist/.relay/drafts.json",
        "dist/.relay/runs.sqlite3",
        "dist/models.local.toml",
        "dist/agents.local.toml",
        "agents.local.toml",
        "models.local.toml",
        "dist/Relay-0.4.exe",
        "docs/screenshots/private.png",
    ]
    allowed = release_files("1.2.3")
    for name in [*allowed, *private]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"example")
    target = package(tmp_path)
    with ZipFile(target) as archive:
        assert "dist/Relay-1.2.exe" in archive.namelist()
        assert not set(private).intersection(archive.namelist())
    with pytest.raises(FileExistsError):
        package(tmp_path)


def test_missing_release_files_do_not_leave_a_partial_zip(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.2.3"')
    with pytest.raises(ValueError, match="Relay-1.2.exe"):
        package(tmp_path)
    assert not list(tmp_path.glob("*.zip"))


def test_malformed_version_cannot_select_a_path():
    with pytest.raises(ValueError):
        release_files("../another-folder")


def test_launcher_targets_packaged_version():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    executable = release_files(project["version"])[0].removeprefix("dist/")
    launcher = (ROOT / "start-relay.cmd").read_text("utf-8")
    assert f'set "RELAY_EXE={executable}"' in launcher


def test_uv_lock_matches_project_version():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))
    versions = [
        pkg["version"] for pkg in lock.get("package", []) if pkg.get("name") == project["name"]
    ]
    assert versions == [project["version"]]


def test_release_whitelist_non_binary_files_exist_in_repo():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    missing = [
        name
        for name in release_files(project["version"])
        if not name.startswith("dist/") and not (ROOT / name).is_file()
    ]
    assert missing == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows CMD")
def test_launcher_reports_missing_version_instead_of_opening_older_build(tmp_path):
    shutil.copyfile(ROOT / "start-relay.cmd", tmp_path / "start-relay.cmd")
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "Relay-0.10.exe").touch()
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", str(tmp_path / "start-relay.cmd"), "self-test"],
        cwd=tmp_path,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert b"Missing Relay-" in result.stdout
