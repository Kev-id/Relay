"""固定的演示文案与实验定义。演示永远不调用模型，数值由同一实验引擎计算。"""

import json

PLAN = {
    "start": 0,
    "end": 100,
    "metrics": {
        "B": "100-x",
        "normal": "abs(x-80)",
        "reverse": "abs(x-30)",
        "expected": "0.75*normal+0.25*reverse",
        "worst": "max(normal,reverse)",
    },
    "constraints": ["worst <= 30"],
    "objective": "expected",
    "direction": "min",
}

ANSWERS = {
    "idea_a": "先只看两地的期望缺口。让 A 获得 x 箱，B 获得 100−x 箱。把 75% 和 25% 作为两个情景的权重，枚举所有整数分配。这条基线反映平均效率。",
    "idea_b": "优先防止低概率情景中出现大面积短缺。以两个情景中较大的缺口为目标，找最小的最坏损失。该策略不依赖概率估计。",
    "critique_a": "B 的方案对风险很敏感，但题目只要求最坏缺口不超过 30 箱。若两种分配均达标，应选择期望损失更小的一种。",
    "critique_b": "A 的方案缺少硬约束。若给 A 地 80 箱，第二种情景会缺 50 箱。应先排除所有超限分配。",
    "plan": """## 先满足缺口上限，再优化平均损失

把 A 地的分配量记为 x。两地总需求恰好为 100 箱，所以各情景总缺口分别为 |x−80| 和 |x−30|。

## 两种思路的分歧
- 只优化期望损失，低概率情景可能超限。
- 只优化最坏情景，可能牺牲不必要的平均效率。

## 实验与验收
枚举 x 从 0 到 100 的所有整数值。排除任一情景缺口超过 30 的分配，比较剩余解的加权缺口。用绝对值不等式独立复核可行区间，并以最小化最坏损失的方案作对照。""",
    "spec": json.dumps(PLAN, ensure_ascii=False, indent=2),
    "draft": "## Allocation under demand uncertainty\n\nThe selected policy allocates 60 boxes to A and 40 to B. It improves the shortage by 10% in every scenario compared with the minimax allocation.",
    "review_a": "数学修正 · 初稿把期望改善误写成了所有情景改善。最坏缺口从 25 增到 30，摘要与结论都要改。",
    "review_b": "表达修正 · 补充基线的 55 / 45 分配，说明为什么 30 箱仍符合要求。建议加入概率变化时的适用边界。",
    "final": """# Allocating emergency supplies under a shortage cap

## Summary
Allocate 60 boxes to A and 40 to B. Relative to a minimax allocation, this reduces the expected shortfall by 10%, from 25 to 22.5 boxes. The worst-case shortfall rises from 25 to 30 boxes, exactly reaching the limit.

## Model
Let x denote the integer allocation to A. The remaining 100 − x boxes go to B. Since supply equals total demand in both scenarios, the total shortfall equals the absolute difference between A's allocation and its demand.

## Results and verification
Of the 101 allocations, 11 satisfy both constraints. The feasible interval is 50 ≤ x ≤ 60. Within it, each additional box sent to A reduces expected shortfall by 0.5. Thus the upper endpoint is optimal.

At x = 60, the two shortfalls are 20 and 30. The minimax alternative, x = 55, yields 25 in both scenarios.

## Sensitivity and limits
The conclusion depends on the first scenario being more likely than the second. With equal probabilities, every feasible allocation has the same expected shortfall. The analysis assumes fixed total demand and no transfers after allocation.""",
    "check_a": "已核对 101 个候选值、11 个可行解以及 0.75 × 20 + 0.25 × 30 = 22.5。最坏缺口符合上限。",
    "check_b": "已核对摘要、正文与基线。修订稿区分了平均收益和最坏情景的代价。",
}
