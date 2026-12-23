import asyncio
import sys

import pytest
from pydantic import ValidationError

from relay.providers import (
    Backend,
    Providers,
    QuotaExceeded,
    RelayError,
    Target,
    cli_flags,
    load_backends,
    parse_cli,
)


def test_only_cli_agents_are_loaded_and_old_keys_are_not_reused(tmp_path):
    assert set(load_backends(tmp_path)) == {"codex", "claude", "agy", "gemini", "opencode"}
    old = tmp_path / "models.local.toml"
    old.write_text(
        '[deepseek]\nkind="chat"\nlabel="legacy"\n[mycli]\nkind="claude"\nlabel="Claude"\nbase_url=""\n'
    )
    before = old.read_bytes()
    loaded = load_backends(tmp_path)
    assert "deepseek" not in loaded and loaded["mycli"].kind == "claude"
    assert old.read_bytes() == before
    with pytest.raises(RelayError, match="Select a CLI again"):
        Providers(loaded).resolve(Target(provider="deepseek"))
    with pytest.raises(ValidationError):
        Backend(kind="chat", label="HTTP")


@pytest.mark.parametrize(
    "kind,option", [("agy", "--effort"), ("claude", "--effort"), ("opencode", "--variant")]
)
def test_native_effort_flags(kind, option):
    flags = cli_flags(kind, reasoning="high")
    assert flags[flags.index(option) + 1] == "high"


def test_codex_cli_reasoning_flag():
    flags = cli_flags("codex", "gpt-5.3", "high")
    assert flags[:2] == ["exec", "--json"]
    assert flags[flags.index("--model") + 1] == "gpt-5.3"
    assert flags[flags.index("-c") + 1] == 'model_reasoning_effort="high"'
    assert flags[-1] == "-"
    # 深度留空时不额外传参，其他 CLI 不传 codex 专属开关。
    assert not any("model_reasoning_effort" in item for item in cli_flags("codex"))
    assert not any(
        "model_reasoning_effort" in item for item in cli_flags("claude", "m", "high")
    )
    assert not any(
        "model_reasoning_effort" in item for item in cli_flags("gemini", "m", "high")
    )


def test_codex_failure_detail():
    with pytest.raises(RelayError, match="rate limit"):
        parse_cli("codex", b'{"type":"turn.failed","error":{"message":"rate limit"}}')


def test_quota_requires_a_failure_signal():
    failure = b'{"type":"turn.failed","error":{"message":"You have hit your usage limit"}}'
    with pytest.raises(QuotaExceeded):
        parse_cli("codex", failure)
    with pytest.raises(QuotaExceeded):
        parse_cli("gemini", b'{"error":{"message":"quota exhausted"}}')
    assert parse_cli("agy", b"Test the quota exhausted case") == "Test the quota exhausted case"
    with pytest.raises(RelayError, match="rate limit"):
        parse_cli("codex", b'{"type":"turn.failed","error":{"message":"rate limit"}}')


def test_agy_nonzero_exit_hides_diagnostics_and_reports_quota(tmp_path, monkeypatch):
    script = tmp_path / "failed.py"
    script.write_text(
        "import sys\nprint('private data. Quota exhausted', file=sys.stderr)\nsys.exit(1)\n",
        encoding="utf-8",
    )

    def command(_):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    provider = Providers({"test": Backend(kind="agy", label="AGY")})
    with pytest.raises(QuotaExceeded, match="quota") as caught:
        asyncio.run(provider.ask(Target(provider="test"), "system", "user", folder=tmp_path))
    assert "private" not in str(caught.value)


def test_cli_parsing():
    with pytest.raises(RelayError) as claude:
        parse_cli(
            "claude",
            b'{"is_error":true,"subtype":"success","result":"Not logged in"}',
        )
    assert "Not logged in" in str(claude.value)
    with pytest.raises(RelayError):
        parse_cli("codex", b'{"type":"turn.failed"}')
    with pytest.raises(RelayError):
        parse_cli("codex", b'{"type":"turn.completed"}')


@pytest.mark.parametrize("kind", ["claude", "codex"])
def test_real_subprocess_with_fake_cli(tmp_path, kind, monkeypatch):
    # 在真实子进程中验证 stdin、编码和输出解析，不发送任何网络请求。
    fixture = tmp_path / "mock cli.py"
    fixture.write_text(
        "import sys, json\n"
        "text = sys.stdin.buffer.read().decode('utf8')\n"
        "if 'exec' in sys.argv:\n"
        "    print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text=text))))\n"
        "    print(json.dumps(dict(type='turn.completed')))\n"
        "else:\n"
        "    print(json.dumps(dict(subtype='success',is_error=False,result=text)))\n",
        encoding="utf-8",
    )

    def command(_):
        return [sys.executable, str(fixture)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)

    async def check():
        service = Providers({kind: Backend(kind=kind, label=kind)})
        data = '中文 & 引号 " / |'
        assert await service.ask(Target(provider=kind), "system", data) == "system\n\n" + data

    asyncio.run(check())


@pytest.mark.parametrize("kind", ["gemini", "agy"])
@pytest.mark.parametrize("writable", [False, True])
def test_argument_cli_uses_selected_folder_and_effort(tmp_path, monkeypatch, kind, writable):
    project = tmp_path / "中文项目"
    project.mkdir()
    (project / "note.txt").write_text("hello")
    script = tmp_path / "fake-agent.py"
    script.write_text(
        """import sys,json,pathlib
args=sys.argv[1:]
assert pathlib.Path('note.txt').read_text()=='hello'
assert args[args.index('--model')+1]=='selected'
if '--print' in args:
    assert args[args.index('--mode')+1] in {'plan','accept-edits'}
    assert args[args.index('--effort')+1]=='high'
    print(args[args.index('--print')+1])
else:
    assert args[args.index('--approval-mode')+1] in {'plan','auto_edit'}
    print(json.dumps({'response':args[args.index('-p')+1]}))
""",
        encoding="utf-8",
    )

    def command(_):
        return [sys.executable, "-X", "utf8", str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    provider = Providers({"test": Backend(kind=kind, label=kind)})
    target = Target(provider="test", model="selected", reasoning="high")
    text = asyncio.run(
        provider.ask(target, "系统", "& 返回中文 |", folder=project, writable=writable)
    )
    assert text.replace("\r\n", "\n") == "系统\n\n& 返回中文 |"


def test_authorized_execution_never_falls_back_to_temp(monkeypatch):
    monkeypatch.setattr("relay.providers.base.cli_command", lambda _: ["stub"])
    providers = Providers({"agent": Backend(kind="opencode", label="OpenCode")})
    with pytest.raises(RelayError, match="project"):
        asyncio.run(providers.ask(Target(provider="agent"), "", "", writable=True))


def test_target_prompt_for_uses_english_role_preference():
    plain = Target(provider="codex")
    assert plain.prompt_for("System prompt") == "System prompt"
    custom = Target(provider="codex", instruction="Be concise")
    assert custom.prompt_for("System prompt") == "Role preference: Be concise\n\nSystem prompt"
