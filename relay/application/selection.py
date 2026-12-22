"""无 Qt 的模型选择、角色分配与模板匹配策略，供桌面控制器与离线测试共用。"""

from collections.abc import Callable, Collection, Mapping, Sequence

from ..core.blueprint import Blueprint, presets
from ..core.review import review_flow
from ..core.sessions.models import Run
from ..core.turn import Selection
from ..providers import Backend, Target
from ..providers import unavailable as cli_unavailable
from .outbox import Draft

AvailabilityCheck = Callable[[Backend], object]


def usable_backends(
    backends: Mapping[str, Backend],
    *,
    is_unavailable: AvailabilityCheck = cli_unavailable,
) -> dict[str, Backend]:
    return {
        key: item
        for key, item in backends.items()
        if key != "offline" and not is_unavailable(item)
    }


def controller_key(
    settings: Mapping[str, object],
    backends: Mapping[str, Backend],
    *,
    is_unavailable: AvailabilityCheck = cli_unavailable,
) -> str:
    key = str(settings.get("controller", ""))
    backend = backends.get(key)
    if key:
        # 已保存的服务失效时让用户重选，不能把内容静默改发给其他服务。
        return key if backend and not is_unavailable(backend) else ""
    for name, item in backends.items():
        if name != "offline" and not is_unavailable(item):
            return name
    return ""


def default_target(
    settings: Mapping[str, object],
    backends: Mapping[str, Backend],
    *,
    is_unavailable: AvailabilityCheck = cli_unavailable,
) -> Target | None:
    key = controller_key(settings, backends, is_unavailable=is_unavailable)
    if not key:
        return None
    if key != settings.get("controller"):
        return Target(provider=key)
    try:
        return Target(
            provider=key,
            model=str(settings.get("controller_model", "")),
            reasoning=str(settings.get("controller_reasoning", "")),
        )
    except ValueError:
        return None


def effective_selection(
    run: Run | None,
    draft: Draft,
    project: str,
    default: Target | None,
) -> Selection:
    if not run:
        choice = draft.choice
        return Selection(
            target=default,
            project=project,
            files=choice.files if choice else (),
        )
    choice = draft.choice
    if run.draft and choice and choice.project == run.job.project:
        return choice
    return Selection.from_run(run)


def record_recent_model(
    settings: dict,
    provider: str,
    model: str,
    *,
    limit: int = 6,
) -> dict:
    recent = settings.setdefault("recent_models", {})
    recent[provider] = list(dict.fromkeys([model, *recent.get(provider, [])]))[:limit]
    return recent


def pick_role_providers(
    backends: Mapping[str, Backend],
    usable: Sequence[str],
    selected: Target | None,
) -> tuple[str, str, str]:
    ordered = list(usable)
    if selected and selected.provider in ordered:
        ordered.remove(selected.provider)
        ordered.insert(0, selected.provider)
    every = [key for key in backends if key != "offline"]
    if not every:
        return "codex", "claude", "codex"
    pool = ordered or every
    first = pool[0]
    second = pool[1] if len(pool) > 1 else first
    return first, second, first


def builtin_workflows(
    backends: Mapping[str, Backend],
    usable: Sequence[str],
    selected: Target | None,
) -> list[Blueprint]:
    flows = presets(*pick_role_providers(backends, usable, selected))
    for flow in flows:
        flow.inherit_selection(selected)
    return flows


def missing_providers(flow: Blueprint, usable: Collection[str]) -> list[str]:
    return list(
        dict.fromkeys(
            node.target.provider for node in flow.nodes if node.target.provider not in usable
        )
    )


def select_scenario_flow(
    scene_name: str,
    flow_names: Mapping[str, str],
    flows: Sequence[Blueprint],
    chair: Target,
    usable: Sequence[str],
) -> Blueprint | None:
    if scene_name == "collaborative-review":
        other = next((key for key in usable if key != chair.provider), None)
        member = Target(provider=other) if other else chair
        return review_flow([chair, member], chair)
    target_name = flow_names.get(scene_name)
    return next((flow for flow in flows if flow.name == target_name), None)
