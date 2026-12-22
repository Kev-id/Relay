"""Headless unit tests for model selection, role allocation, and template rules."""

from relay.application import selection as policy
from relay.application.outbox import Draft
from relay.core.sessions.models import Job, Run
from relay.core.turn import Selection
from relay.providers import Backend, Target


def _backends() -> dict[str, Backend]:
    return {
        "offline": Backend(label="Offline", kind="codex"),
        "codex": Backend(label="Codex", kind="codex"),
        "claude": Backend(label="Claude", kind="claude"),
        "agy": Backend(label="AGY", kind="agy"),
    }


def test_controller_key_does_not_silently_substitute_unavailable_saved_service():
    backends = _backends()
    missing = lambda item: item.kind == "codex"  # noqa: E731

    # Saved controller became unavailable -> returns empty instead of silently switching.
    assert (
        policy.controller_key({"controller": "codex"}, backends, is_unavailable=missing) == ""
    )
    assert (
        policy.default_target({"controller": "codex"}, backends, is_unavailable=missing) is None
    )

    # No saved controller -> picks first usable non-offline service.
    assert policy.controller_key({}, backends, is_unavailable=missing) == "claude"
    assert policy.default_target({}, backends, is_unavailable=missing) == Target(
        provider="claude"
    )


def test_default_target_restores_saved_model_and_reasoning_or_handles_invalid_values():
    backends = _backends()
    ok_check = lambda _: ""  # noqa: E731
    settings = {
        "controller": "codex",
        "controller_model": "gpt-5.4",
        "controller_reasoning": "high",
    }
    assert policy.default_target(settings, backends, is_unavailable=ok_check) == Target(
        provider="codex", model="gpt-5.4", reasoning="high"
    )

    bad = {**settings, "controller_reasoning": "invalid-depth"}
    assert policy.default_target(bad, backends, is_unavailable=ok_check) is None


def test_effective_selection_respects_empty_draft_and_locked_runs():
    default = Target(provider="codex", model="m1")
    draft = Draft(
        choice=Selection(
            target=Target(provider="claude", model="m2"),
            project="/proj-a",
            files=("a.py",),
        )
    )

    # Empty home session keeps draft files with current default target and project.
    empty = policy.effective_selection(None, draft, "/proj-b", default)
    assert empty == Selection(target=default, project="/proj-b", files=("a.py",))

    # Draft run uses staged draft choice only when project still matches.
    draft_run = Run(
        job=Job(template="draft", project="/proj-a", controller=default), status="draft"
    )
    assert policy.effective_selection(draft_run, draft, "/proj-a", default) == draft.choice

    other_proj_run = Run(
        job=Job(template="draft", project="/proj-b", controller=default), status="draft"
    )
    assert policy.effective_selection(
        other_proj_run, draft, "/proj-b", default
    ) == Selection.from_run(other_proj_run)

    # Non-draft run ignores draft overrides.
    running = Run(
        job=Job(template="draft", project="/proj-a", controller=default), status="running"
    )
    assert policy.effective_selection(running, draft, "/proj-a", default) == Selection.from_run(
        running
    )


def test_record_recent_model_deduplicates_and_caps_entries():
    settings: dict = {"recent_models": {"codex": ["m1", "m2", "m3", "m4", "m5", "m6"]}}
    recent = policy.record_recent_model(settings, "codex", "m3")
    assert recent["codex"] == ["m3", "m1", "m2", "m4", "m5", "m6"]
    recent = policy.record_recent_model(settings, "codex", "m7")
    assert recent["codex"] == ["m7", "m3", "m1", "m2", "m4", "m5"]


def test_role_providers_builtin_workflows_and_scenario_selection():
    backends = _backends()
    selected = Target(provider="agy", model="gemini-pro", reasoning="high")

    assert policy.pick_role_providers(backends, ["codex", "agy"], selected) == (
        "agy",
        "codex",
        "agy",
    )
    assert policy.pick_role_providers({"offline": backends["offline"]}, [], None) == (
        "codex",
        "claude",
        "codex",
    )

    flows = policy.builtin_workflows(backends, ["codex", "agy"], selected)
    assert flows
    for flow in flows:
        for node in flow.nodes:
            if node.target.provider == "agy":
                assert node.target.model == "gemini-pro"
                assert node.target.reasoning == "high"

    # Collaborative review pairs chair with a distinct usable peer when available.
    review = policy.select_scenario_flow(
        "collaborative-review", {}, flows, selected, ["agy", "codex"]
    )
    assert review is not None
    providers = {node.target.provider for node in review.nodes}
    assert providers == {"agy", "codex"}
    assert policy.missing_providers(review, ["agy", "codex"]) == []
    assert policy.missing_providers(review, ["agy"]) == ["codex"]

    # Named scenario lookup matches flow by name.
    chosen = policy.select_scenario_flow(
        "demo", {"demo": flows[0].name}, flows, selected, ["agy", "codex"]
    )
    assert chosen is flows[0]
