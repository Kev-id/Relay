"""根据参与者生成普通工作流。独立回答、交叉复核和裁决都有明确的依赖。"""

from ..providers import Target
from .blueprint import Blueprint, Node, ReviewTrigger
from .sessions.models import MAX_NODES

ANGLES = (
    "先核对现有材料能支持什么，从最简单的可行基线出发",
    "寻找常规做法会失效的情形，提出依赖不同核心假设的替代方案",
    "重点评估边界条件、失效情形和验证成本",
    "从最终使用者和维护成本出发",
)


def review_flow(
    members: list[Target], chair: Target, *, cross_check: bool = True, respond: bool = False
) -> Blueprint:
    """交叉复核只读取下一位的答案。请求数量随人数线性增长。"""
    count = len(members)
    if not 2 <= count <= len(ANGLES):
        raise ValueError("联合评审需要 2 至 4 位参与者")
    if respond and (not cross_check or 3 * count + 1 > MAX_NODES):
        raise ValueError("回应质疑需要开启交叉复核，且总节点数不能超过上限")
    candidates = []
    for i, person in enumerate(members):
        angle = "按指定的角色偏好" if person.instruction else ANGLES[i]
        candidates.append(
            Node(
                id=f"idea_{i + 1}",
                name=f"独立方案 {chr(65 + i)}",
                target=person.model_copy(deep=True),
                instruction=(
                    f"{angle}，独立回答用户问题。列出关键假设、依据、可复现的验证方法、"
                    "风险与未知项。说明什么结果会推翻本方案。不要假称做过实验或臆测其他人的答案。"
                ),
            )
        )
    reviews = []
    if cross_check:
        for i, reviewer in enumerate(members):
            other = candidates[(i + 1) % count]
            reviews.append(
                Node(
                    id=f"review_{i + 1}",
                    name=f"复核方案 {other.name[-1]}",
                    target=reviewer.model_copy(deep=True),
                    needs=[other.id],
                    instruction=(
                        "只根据用户要求、可核实材料和收到的候选方案审阅。指出最重要的反例、"
                        "证据不足的断言、可保留之处和可以具体实施的修正。"
                        "用原始材料或最小算例检验影响最大的主张，写明什么选择会因此改变。"
                        "未核实的项目明确标注，不为凑数提出修改。"
                    ),
                )
            )
    responses = []
    if respond:
        for i, author in enumerate(candidates):
            review = reviews[i - 1]
            responses.append(
                Node(
                    id=f"response_{i + 1}",
                    name=f"方案 {author.name[-1]} 回应质疑",
                    target=author.target.model_copy(deep=True),
                    needs=[author.id, review.id],
                    when=ReviewTrigger(review=review.id),
                    instruction=(
                        "你是原方案作者。对照收到的原案、复核和原始材料，回应影响最大的质疑。"
                        "说明接受、反驳或暂无法判断的理由。用可复查的依据说明原结论和修改后的差异。"
                        "只写改动和仍缺什么，不重复全文，不添加新的评审轮次。"
                    ),
                )
            )
    upstream = [*candidates, *reviews, *responses]
    decide = Node(
        id="conclusion",
        name="综合结论",
        target=chair.model_copy(deep=True),
        needs=[n.id for n in upstream],
        instruction=(
            "先给用户可直接使用的答案，再按候选编号比较依据和分歧，说明采纳与舍弃的理由。"
            "依据证据裁决，避免按票数决定。列出需要人工核实的结论以及下一步验证方法。"
            "核对评审本身是否有误。说明对原案做的实质修改和切换方案的条件，保留用户要求的不同方案。"
            "有作者回应时对照原案、质疑和回应，保留证据更强的判断。"
            "条件未触发不等于验证通过。如果缺少方案或复核，注明缺口，不要补造。"
        ),
    )
    return Blueprint(
        name="联合评审" if cross_check else "多模型对照",
        nodes=[*upstream, decide],
        parallel=count,
    )
