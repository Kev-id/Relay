import pytest

from relay.legacy.demo import PLAN
from relay.legacy.experiment import solve


def test_known_optimum_and_sensitivity():
    summary, rows = solve(PLAN)
    assert summary["total"] == len(rows) == 101 and summary["feasible"] == 11
    assert summary["best"]["x"] == 60 and summary["best"]["expected"] == 22.5
    assert not rows[80]["feasible"]
    for cap, x in [(25, 55), (35, 65)]:
        plan = {**PLAN, "constraints": [f"worst <= {cap}"]}
        assert solve(plan)[0]["best"]["x"] == x


@pytest.mark.parametrize(
    "expr",
    [
        "x.real",
        "sum([x])",
        "x[0]",
        "open('x')",
        "float('inf')",
        "__import__('os')",
        "unknown+1",
        "1e999",
        "2**1000",
    ],
)
def test_rejects_unknown_and_unbounded_expressions(expr):
    spec = {**PLAN, "metrics": {"expected": expr}, "constraints": []}
    with pytest.raises((ValueError, OverflowError)):
        solve(spec)


def test_limits_and_maximization():
    with pytest.raises(ValueError):
        solve({**PLAN, "end": 5001})
    best, _ = solve({**PLAN, "direction": "max", "constraints": []})
    assert best["best"]["x"] == 0
