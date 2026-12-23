"""单个节点：上下文拼装、模型调用、原生执行与变更记录。"""

import asyncio
import json
import time
from contextlib import nullcontext
from pathlib import Path

from ...providers import QuotaExceeded, RelayError
from ..blueprint import Node
from ..sessions.models import Report, Step
from ..turn import checked_files
from ..workspace import Workspace, compare
from .models import structured
from .planner import split_report
from .prompts import INSTRUCTIONS, NATIVE, READ


class NodeMixin:
    async def execute_node(self, node: Node):
        async with self.pool:
            target = node.target
            prev = [s for s in self.run.previous.get(node.id, []) if s.reason != "原生执行确认"]
            step = Step(
                title=node.name,
                source=f"{target.provider} · {target.model or '默认'}",
                prompt=target.prompt_for(node.instruction),
                attempt=len(prev) + 1,
                origin="controller" if node.id in self.run.spawned else "plan",
                reason=self.run.notes.get(f"spawn:{node.id}", ""),
            )
            self.run.steps[node.id] = step

            last_update = 0.0

            def log(msg):
                nonlocal last_update
                step.log.append(time.strftime("%H:%M:%S") + "  " + msg)
                step.log = step.log[-150:]
                step.activity = msg.strip()[:160]
                now = time.monotonic()
                # 终端会瞬间产生很多事件，限制快照写入频率。写盘后和结束时仍立即落库。
                if now - last_update >= 0.3 or step.changes or step.state != "running":
                    self.save(self.run)
                    last_update = now

            lock = self.lock if node.mode == "native" else nullcontext()
            queued = node.mode == "native" and self.lock.locked()
            if queued:
                log("排队等待上一个原生节点结束")
            try:
                if node.mode == "native" and self.run.native_grant != node.id:
                    step.state = "waiting"
                    step.reason = "原生执行确认"
                    step.report = Report(summary="原生节点会直接修改项目文件，等待授权。")
                    log("原生执行需要用户确认")
                    return
                if node.mode == "native":
                    self.run.native_grant = ""
                async with lock:
                    if queued:
                        log("轮到本节点，开始原生执行")
                    # 命令即使失败也可能已经修改了项目。一次授权只能执行一次原生调用。
                    retries = 0 if node.mode == "native" else node.retries
                    for attempt in range(retries + 1):
                        log("启动节点" if not attempt else f"重试 {attempt}/{retries}")
                        if not attempt:
                            step.activity = f"等待 {target.provider} 返回"
                            self.save(self.run)
                        try:
                            async with asyncio.timeout(node.timeout):
                                await self.invoke(node, step, log)
                            break
                        except QuotaExceeded:
                            step.quota_exhausted = True
                            raise
                        except (RelayError, TimeoutError) as exc:
                            if attempt == retries:
                                raise
                            log(str(exc) or "执行超时")
                            await asyncio.sleep(2**attempt)
                step.state = "waiting" if node.confirm or step.question else "completed"
                if step.state == "waiting" and not step.changes:
                    log("等待人工处理")
                elif step.state == "waiting":
                    log("改动已写入项目，等待人工处理")
                elif step.changes:
                    log(f"完成 · {len(step.changes)} 个文件已写入项目")
                else:
                    log("完成")
            except asyncio.CancelledError:
                step.state = "cancelled"
                raise
            except Exception as exc:
                step.state = "failed"
                if isinstance(exc, TimeoutError):
                    step.error = "执行超时"
                elif isinstance(exc, (RelayError, OSError)):
                    step.error = str(exc)
                else:
                    step.error = f"节点执行异常 · {type(exc).__name__}"
                log(step.error)
            finally:
                step.finished = time.time()
                self.save(self.run)

    async def invoke(self, node: Node, step: Step, log):
        job = self.run.job
        ancestors = self.flow.ancestors(node)
        direct = [n for n in self.flow.nodes if n.id in node.needs]
        distant = [n for n in ancestors if n.id not in node.needs]
        project = Workspace(Path(job.project)) if job.project else None
        step_by_id = self.run.steps
        step.changes = []

        def delivered(item: Node) -> dict:
            saved = step_by_id[item.id]
            # 直接上游拿到完整交付，不截断；更早的节点只给摘要。
            return {
                "name": item.name,
                "output": saved.text,
                "report": saved.report.model_dump(exclude_defaults=True),
            }

        upstream = {}
        for n in direct:
            if n.id not in step_by_id or step_by_id[n.id].state != "completed":
                continue
            upstream[n.id] = delivered(n)
        earlier = {}
        for item in distant:
            saved = step_by_id.get(item.id)
            if not saved or saved.state != "completed":
                continue
            report = saved.report.brief()
            summary = report["summary"] or saved.text[:600]
            entry = {"name": item.name, "summary": summary}
            # 跨轮保留可核查的依据与风险，避免不断复制完整上游内容。
            for key in ("checks", "risks"):
                if key in report:
                    entry[key] = report[key]
            earlier[item.id] = entry
        context = {
            "task": job.question,
            "shared_context": job.context,
            "upstream": upstream,
            "user_notes": self.run.notes.get(node.id, ""),
        }
        if earlier:
            context["earlier_summaries"] = earlier
        touched = sorted(
            {change.path for item in ancestors for change in step_by_id[item.id].changes}
        )
        if touched:
            context["modified_files"] = touched[:120]
        if job.attachment:
            context["attachment"] = job.attachment
        last = next((s for s in reversed(self.run.previous.get(node.id, ())) if s.text), None)
        if last:
            context["previous_output"] = last.text[:12000]
        missing = {
            item.id: item.name
            for item in direct
            if item.id in step_by_id and step_by_id[item.id].state == "skipped"
        }
        if missing:
            context["skipped_upstream"] = missing
            reasons = {key: step_by_id[key].reason for key in missing if step_by_id[key].reason}
            if reasons:
                context["skip_reasons"] = reasons
        if job.files:
            context["priority_paths"] = checked_files(job.project, job.files)

        writable = node.mode == "native"
        rules = NATIVE if writable else READ
        system = f"{INSTRUCTIONS}\n{node.instruction}\n{rules}"
        step.prompt = node.target.prompt_for(system)
        step.context = json.dumps(context, ensure_ascii=False)

        def usage(count):
            step.tokens += count

        before = None
        notes = []
        if writable:
            if not project:
                raise RelayError("原生执行需要先打开项目")
            before = await asyncio.to_thread(project.capture)
            if before.skipped:
                log(f"{len(before.skipped)} 个敏感或超大文件不纳入撤销快照")
        if project:
            log(f"在项目目录{'执行' if writable else '分析'} · {project.root}")
        try:
            step.text = await self.providers.ask(
                node.target,
                system,
                step.context,
                folder=project.root if project else None,
                writable=writable,
                seconds=node.timeout,
                log=log,
                usage=usage,
            )
            if asyncio.current_task().cancelling():
                raise asyncio.CancelledError
        finally:
            # 取消或失败时，CLI 仍可能已修改文件。快照必须在释放项目锁之前完成。
            if before is not None:
                after = await asyncio.to_thread(project.capture)
                notes = self.record_native(step, before, after, log)

        clean, report = split_report(step.text)
        if clean != step.text:
            step.text = clean or report.summary
        if step.changes:
            report.files = [f"{c.path}（{c.operation}）" for c in step.changes]
        report.risks = list(dict.fromkeys([*report.risks, *notes]))
        step.report = report
        data = structured(step.text)
        if set(data) == {"question"} and isinstance(data["question"], str):
            step.question = data["question"].strip()
            if not step.question:
                raise RelayError("节点请求澄清但未给出问题")

    def record_native(self, step: Step, before, after, log):
        """原生执行结束后按真实磁盘状态生成撤销记录。"""
        notes = []
        created = sorted(after.skipped - set(before.files) - before.skipped)
        vanished = sorted(before.skipped - set(after.files) - after.skipped)
        unsnapshottable = sorted(set(before.files) & after.skipped)
        if created:
            notes.append("新增文件未纳入撤销：" + "、".join(created[:6]))
        if vanished:
            notes.append("原有敏感或超大文件已不在磁盘：" + "、".join(vanished[:6]))
        if unsnapshottable:
            notes.append(
                "文件变为敏感、超大或链接，未纳入撤销：" + "、".join(unsnapshottable[:6])
            )
        for text in notes:
            log(text)
        try:
            changes = compare(before.files, after.files, before.skipped | after.skipped)
        except RelayError as exc:
            notes.append(f"{exc}。本节点改动未纳入撤销快照")
            log(notes[-1])
            return notes
        if not changes:
            log("项目内容没有变化")
            return notes
        step.changes = changes
        self.run.applied.extend(changes)
        log(f"{len(changes)} 个文件改动已写入项目，可整体撤销")
        return notes
