"""对运行快照做一次轻量整理。状态卡、步骤导航与交付预览共用相同的顺序。"""

from dataclasses import dataclass

from .sessions.models import Run


@dataclass(frozen=True)
class Progress:
    order: tuple[str, ...]
    running: tuple[str, ...]
    waiting: tuple[str, ...]
    failed: tuple[str, ...]
    finished: tuple[str, ...]
    skipped: tuple[str, ...]
    final_outputs: tuple[str, ...]

    @property
    def attention(self):
        return self.failed + self.waiting

    @classmethod
    def of(cls, run: Run):
        flow = run.job.flow
        order = (
            tuple(n.id for group in flow.layers() for n in group) if flow else tuple(run.steps)
        )
        states = {key: run.steps[key].state for key in order if key in run.steps}

        def matching(*values):
            return tuple(k for k, state in states.items() if state in values)

        # 用依赖关系查找终点，完成得最晚的节点未必是主交付。
        parents = {key for node in flow.nodes for key in node.needs} if flow else set()
        finished = matching("completed")
        return cls(
            order,
            matching("running"),
            matching("waiting"),
            matching("failed"),
            finished,
            matching("closed", "skipped"),
            tuple(k for k in finished if k not in parents and run.steps[k].text),
        )

    def focus(self, run: Run):
        if run.status == "running":
            return next(iter(self.running or self.attention), "")
        if self.attention:
            return self.attention[0]
        return next(iter(self.final_outputs), self.finished[-1] if self.finished else "")

    def next_attention(self, current=""):
        keys = self.attention
        if not keys:
            return ""
        if current not in keys:
            return keys[0]
        return keys[(keys.index(current) + 1) % len(keys)]
