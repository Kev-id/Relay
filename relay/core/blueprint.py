"""通用任务图。依赖决定执行顺序和上下文，画布分列只是图的一种投影。"""

from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..providers import Target


class ReviewTrigger(BaseModel):
    """只在指定复核节点报告影响决策的质疑时回应。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    review: str


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    name: str = Field(min_length=1, max_length=64)
    target: Target
    instruction: str = Field(min_length=1, max_length=6000)
    needs: list[str] = Field(default_factory=list)
    mode: Literal["read", "native"] = "read"
    confirm: bool = False
    when: Annotated[str, Field(max_length=120)] | ReviewTrigger = ""
    timeout: int = Field(default=600, ge=30, le=7200)
    retries: int = Field(default=0, ge=0, le=3)

    @field_validator("mode", mode="before")
    @classmethod
    def upgrade_legacy_mode(cls, value):
        # 旧计划的文件提案改为逐次授权执行，绝不沿用旧的自动写入权限。
        return "native" if value == "edit" else value


class Blueprint(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=64)
    nodes: list[Node] = Field(min_length=1, max_length=32)
    parallel: int = Field(default=3, ge=1, le=8)

    @model_validator(mode="after")
    def check_graph(self) -> Self:
        ids = {n.id for n in self.nodes}
        if len(ids) != len(self.nodes):
            raise ValueError("节点编号不能重复")
        for node in self.nodes:
            if set(node.needs) - ids or len(set(node.needs)) != len(node.needs):
                raise ValueError(f"{node.name} 引用了不存在或重复的依赖")
            if node.when and not node.needs:
                raise ValueError("条件节点需要上游输入")
            if isinstance(node.when, ReviewTrigger) and node.when.review not in node.needs:
                raise ValueError(f"{node.name} 必须依赖触发回应的复核节点")
        try:
            self.layers()
        except CycleError as exc:
            raise ValueError("依赖不能成环") from exc
        return self

    def inherit_selection(self, selected: Target | None):
        """内置模板和新生成的计划沿用当前 Agent 的具体模型，保留显式分工。"""
        if selected is None:
            return
        for node in self.nodes:
            target = node.target
            if target.provider == selected.provider and not target.model:
                target.model = selected.model
                target.reasoning = target.reasoning or selected.reasoning

    def layers(self) -> list[list[Node]]:
        nodes = {n.id: n for n in self.nodes}
        graph = TopologicalSorter({n.id: n.needs for n in self.nodes})
        graph.prepare()
        layers = []
        while graph.is_active():
            ready = graph.get_ready()
            layers.append([nodes[key] for key in ready])
            graph.done(*ready)
        return layers

    def ancestors(self, node: Node) -> list[Node]:
        wanted = set(node.needs)
        ordered = [item for layer in self.layers() for item in layer]
        for item in reversed(ordered):
            if item.id in wanted:
                wanted.update(item.needs)
        return [item for item in ordered if item.id in wanted]


def presets(first: str, second: str, native: str = "codex") -> list[Blueprint]:
    """预设只描述数据。用户可以编辑、保存、导入任意一份。"""

    def node(key, name, job, deps="", model=first, mode="read", confirm=False):
        return Node(
            id=key,
            name=name,
            target=Target(provider=model),
            instruction=job,
            needs=deps.split(),
            mode=mode,
            confirm=confirm,
        )

    def flow(name, *nodes):
        return Blueprint(name=name, nodes=list(nodes))

    a = node("a", "方案 A", "用现有证据建立最简可行基线，说明关键假设及推翻它的条件。")
    b = node(
        "b",
        "方案 B",
        "独立寻找常规做法会失效的具体情形，设计替代方案，指出何时替代方案反而更差。",
        model=second,
    )
    discussion = [
        a,
        b,
        node("cross_a", "质疑 B", "对照 A，核查 B 是否真的改变决策，给反例或支持证据。", "a b"),
        node(
            "cross_b",
            "质疑 A",
            "对照 B，核查 A 的前提，找出让 A 失效的最小条件。",
            "a b",
            second,
        ),
        node(
            "decision",
            "综合决策",
            "对照原案逐项裁决关键分歧，保留成立的反例，指出哪些修改影响了选择。"
            "给出推荐路线、切换条件和验收方法，删去不改变决策的附加步骤。",
            "a b cross_a cross_b",
            confirm=True,
        ),
    ]
    return [
        flow(
            "直接处理",
            node(
                "agent",
                "项目助手",
                "完成用户任务。按需查看项目、修改文件并验证结果，否则直接回答。",
                mode="native",
            ),
        ),
        flow(
            "并行研讨",
            *discussion,
            node(
                "deliver",
                "执行与交付",
                "按确认的方案完成用户任务，给出成果和待核对项。",
                "decision",
                mode="native",
            ),
        ),
        flow(
            "开发与评审",
            node("design", "需求与设计", "分析现有代码，给出实现与测试计划。", confirm=True),
            node(
                "build",
                "实现",
                "实现功能，补充测试并运行验证，记录实际结果。",
                "design",
                native,
                "native",
            ),
            node(
                "quality", "质量审查", "核对需求与代码差异，列出有依据的缺陷。", "build", second
            ),
            node("tests", "测试审查", "检查边界场景、兼容性和测试覆盖。", "build"),
            node(
                "fix",
                "修正与验证",
                "按评审修正问题，执行相关测试，总结交付。",
                "quality tests",
                native,
                "native",
            ),
        ),
        flow(
            "调研与写作",
            a,
            b,
            node(
                "draft",
                "撰写",
                "根据两路材料撰写目标文档，证据不足处明确标注。",
                "a b",
                mode="native",
            ),
            node("review", "独立审阅", "给出具体的事实与逻辑修正建议。", "draft", second),
            node(
                "publish", "定稿", "复核建议，将完整修订稿写入项目。", "review", mode="native"
            ),
        ),
        flow(
            "数模竞赛",
            *discussion,
            node(
                "compute",
                "实验与图表",
                "按方案编写并运行可复现实验脚本，输出数据、图表和真实结果。",
                "decision",
                native,
                "native",
            ),
            node(
                "paper",
                "论文初稿",
                "撰写 MCM/ICM 英文候选稿 paper.md，只引用可验证的结果，缺失处注明。",
                "compute",
                mode="native",
            ),
            node("math", "模型复核", "核对计算、假设和敏感性，列出具体修正。", "paper"),
            node("text", "论文复核", "审查问题覆盖、引文、图表和英文表达。", "paper", second),
            node(
                "final",
                "主笔修订",
                "结合两份意见修订 paper.md，报告待人工核对项。",
                "math text",
                mode="native",
            ),
        ),
        flow(
            "深度评审",
            a,
            b,
            node("merge", "合并方案", "比较 A/B，合成一份完整方案，标出仍有分歧的点。", "a b"),
            node(
                "review_a",
                "独立审阅 A",
                "按验收标准审阅合并方案，列出必须修正的问题。",
                "merge",
            ),
            node(
                "review_b",
                "独立审阅 B",
                "从风险、边界条件和遗漏审阅合并方案，给出具体修改。",
                "merge",
                second,
            ),
            node(
                "revision",
                "修订定稿",
                "逐条处理两份审阅意见，输出最终版本并说明未采纳项。",
                "review_a review_b",
                mode="native",
            ),
        ),
    ]
