"""调度主循环、节点入队与收尾。"""

import asyncio
import time
from pathlib import Path

from ...providers import RelayError, Target
from ..blueprint import Node, ReviewTrigger
from ..sessions.models import MAX_PARALLEL, Step
from ..workspace import checkpoint


def skip_reason(node: Node, steps: dict[str, Step]) -> str:
    """所有依赖就绪后判断条件，不从普通回答里猜测是否发生争议。"""
    condition = node.when
    if isinstance(condition, ReviewTrigger):
        if any(steps[key].state != "completed" for key in node.needs):
            return "缺少原案或复核，未触发回应"
        checks = steps[condition.review].report.checks
        if not checks:
            return "复核未返回有效核查记录，交由终审判断"
        if not any(c.status in {"反例", "待核"} and c.impact for c in checks):
            return "复核未报告影响选择的质疑"
    elif condition and not any(
        steps[key].state == "completed" and condition in steps[key].text for key in node.needs
    ):
        return "未匹配上游输出条件"
    return ""


class RunnerMixin:
    async def execute(self):
        """调度节点，合并事件，按会话策略唤醒总控。"""
        active: dict[asyncio.Task, str] = {}
        waiter = None
        if self.run.job.checkpoint and not self.run.checkpoint and self.run.job.project:
            sha = await asyncio.to_thread(checkpoint, Path(self.run.job.project), self.run.id)
            if sha:
                self.run.checkpoint = sha
                self.chat("system", f"已创建 Git 检查点 {sha[:7]}。")
            else:
                self.chat(
                    "system",
                    "未能创建 Git 检查点：请确认项目是已有提交的 Git 仓库；"
                    "本次运行仍可用 Relay 快照撤销。",
                )
        try:
            while True:
                if self.run.pending_user and not any(
                    item.startswith("用户消息") for item in self.events
                ):
                    self.events.append(f"用户消息 ×{self.run.pending_user}")
                self.fill(active)
                if self.stop_reason:
                    await self.halt(active)
                    return
                if not active:
                    if await self.maybe_supervise(idle=True):
                        continue
                    self.finalize()
                    return
                waiter = asyncio.create_task(self.wake.wait())
                done, _ = await asyncio.wait(
                    [*active, waiter], return_when=asyncio.FIRST_COMPLETED
                )
                if waiter in done:
                    self.wake.clear()
                    if self.run.pending_user and not any(
                        item.startswith("用户消息") for item in self.events
                    ):
                        self.events.append(f"用户消息 ×{self.run.pending_user}")
                else:
                    waiter.cancel()
                    await asyncio.gather(waiter, return_exceptions=True)
                    # 同一个事件循环里完成的节点合并成一次总控唤醒。
                    await asyncio.sleep(0.01)
                batch = []
                for task in [item for item in active if item.done()]:
                    key = active.pop(task)
                    task.result()
                    batch.append(key)
                if batch:
                    self.events.append(self.describe(batch))
                await self.maybe_supervise()
        finally:
            if waiter is not None and not waiter.done():
                waiter.cancel()
                await asyncio.gather(waiter, return_exceptions=True)
            for task in active:
                task.cancel()
            if active:
                await asyncio.gather(*active, return_exceptions=True)

    def quota_blocked(self, target: Target) -> bool:
        """只约束本次工作流当前失败的同一服务和模型。用户重试会归档该次失败。"""
        return any(
            node.target.provider == target.provider
            and node.target.model == target.model
            and (step := self.run.steps.get(node.id)) is not None
            and step.state == "failed"
            and step.quota_exhausted
            for node in self.flow.nodes
        )

    def fill(self, active: dict[asyncio.Task, str]):
        """把当前可运行且未超并发上限的节点放进任务池。"""
        steps = self.run.steps
        modes = {node.id: node.mode for node in self.flow.nodes}
        native_running = any(modes.get(key) == "native" for key in active.values())
        gate_pending = any(
            step.state == "waiting" and step.reason == "原生执行确认" for step in steps.values()
        )
        limit = min(self.flow.parallel, MAX_PARALLEL)
        for ordered in self.flow.layers():
            for node in ordered:
                if node.id in steps or node.id in active.values():
                    continue
                if not all(
                    steps.get(k) and steps[k].state in {"completed", "skipped"}
                    for k in node.needs
                ):
                    continue
                if reason := skip_reason(node, steps):
                    steps[node.id] = Step(
                        title=node.name,
                        source="条件",
                        state="skipped",
                        reason=reason,
                        finished=time.time(),
                    )
                    continue
                if (
                    len(active) >= limit
                    or native_running
                    or (node.mode == "native" and active)
                    or (node.mode == "native" and gate_pending)
                    or self.quota_blocked(node.target)
                ):
                    continue
                if node.mode == "native":
                    native_running = True
                active[asyncio.create_task(self.execute_node(node))] = node.id

    def describe(self, keys: list[str]) -> str:
        words = {
            "completed": "完成",
            "failed": "失败",
            "waiting": "等待处理",
            "cancelled": "中止",
            "closed": "关闭",
            "skipped": "跳过",
        }
        parts = []
        for key in keys:
            step = self.run.steps.get(key)
            if step:
                parts.append(f"{step.title}（{words.get(step.state, step.state)}）")
        return "节点结束：" + "、".join(parts)

    async def maybe_supervise(self, *, idle: bool = False) -> bool:
        if not self.supervised or not self.events:
            return False
        policy = self.run.job.supervision
        if not self.run.pending_user:
            if policy == "manual":
                self.events.clear()
                return False
            if policy == "milestone" and not idle:
                # 先让就绪的节点继续执行，空闲时合并汇报。
                return False
            # 原生授权由本地操作卡处理。问题、失败和普通确认仍交给总控。
            attention = [
                step for step in self.run.steps.values() if step.state in {"waiting", "failed"}
            ]
            if attention and all(
                step.state == "waiting" and step.reason == "原生执行确认" for step in attention
            ):
                self.events.clear()
                return False
            if self.quota_blocked(self.run.job.controller):
                self.events.clear()
                return False
        limit = self.run.job.wake_limit
        if self.run.wakes >= limit:
            if not self.capped_logged:
                self.chat("system", f"总控唤醒已达 {limit} 次上限，接下来按现有计划执行。")
                self.capped_logged = True
            self.events.clear()
            return False
        await self.supervise()
        return True

    def finalize(self):
        steps = self.run.steps
        failed = [s for s in steps.values() if s.state == "failed"]
        if failed:
            raise RelayError(" · ".join(f"{s.title} {s.error}" for s in failed))
        if any(s.state == "waiting" for s in steps.values()):
            self.run.status = "waiting"
            return
        self.close_unreachable()
        failed = [s for s in steps.values() if s.state == "failed"]
        if failed:
            raise RelayError(" · ".join(f"{s.title} {s.error}" for s in failed))
        if any(s.state == "waiting" for s in steps.values()):
            self.run.status = "waiting"
            return
        if len(steps) == len(self.flow.nodes) and all(
            s.state in {"completed", "skipped", "closed"} for s in steps.values()
        ):
            if any(s.state in {"completed", "skipped"} for s in steps.values()):
                self.run.status = "completed"
            else:
                self.run.status = "cancelled"
                self.run.error = "所有节点都已关闭或跳过"
            return
        raise RelayError("仍有未完成的依赖，请检查节点")

    def close_unreachable(self):
        """依赖已关闭或中止的节点不再可能执行，标记关闭以正常收尾。"""
        steps = self.run.steps
        changed = True
        while changed:
            changed = False
            for node in self.flow.nodes:
                if node.id in steps:
                    continue
                if any(
                    steps.get(k) and steps[k].state in {"closed", "failed", "cancelled"}
                    for k in node.needs
                ):
                    steps[node.id] = Step(
                        title=node.name,
                        source="总控",
                        state="closed",
                        finished=time.time(),
                        origin="controller" if node.id in self.run.spawned else "plan",
                        reason="上游未完成或已关闭",
                    )
                    changed = True

    async def halt(self, active: dict[asyncio.Task, str]):
        for task in list(active):
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
        active.clear()
        self.run.interrupt(self.stop_reason or "总控已停止任务")
        self.chat("system", "总控已停止这次运行，已完成节点的改动保留在项目中。")
