"""单变量整数搜索。只解释有限的数值表达式，不执行模型输出的程序。

本文件只依赖标准库，随实验结果导出。复算命令为 python experiment.py。
"""

import ast
import csv
import json
import math
import operator
from pathlib import Path

OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: math.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}
RELATIONS = {
    ast.LtE: operator.le,
    ast.GtE: operator.ge,
    ast.Lt: operator.lt,
    ast.Gt: operator.gt,
    ast.Eq: operator.eq,
}
FUNCTIONS = {"abs": abs, "max": max, "min": min, "sqrt": math.sqrt, "log": math.log}

FORMAT = """
仅返回一个 JSON 对象，不要代码围栏。把已选路线表示为一维整数枚举，示例
{"start":0,"end":100,"metrics":{"y":"100-x","gap":"abs(x-y)"},
 "constraints":["gap <= 30"],"objective":"gap","direction":"min"}
start 和 end 含两端，范围内最多 5001 个整数。变量名固定为 x。
metrics 按依赖顺序定义 1 到 12 个指标，值必须是字符串，可引用 x 和已定义的指标。
名称用英文字母开头。表达式支持实数、括号、+ - * / ** 和 abs min max sqrt log。
constraints 最多 8 条，每条只用一次比较 <= >= == < > 。direction 只用 min 或 max。
objective 填指标名称。严格对应原始数字、单位和约束，不许以示例替代本题。
若不能忠实表示，返回 {"unsupported":"具体原因"}，不得编造简化题。
"""


def parse(expression: str) -> ast.expr:
    if not isinstance(expression, str) or not 0 < len(expression) <= 180:
        raise ValueError("表达式必须为 1 到 180 字符")
    tree = ast.parse(expression.strip(), mode="eval").body
    if len(list(ast.walk(tree))) > 64:
        raise ValueError("单条表达式过于复杂")
    return tree


def number(node: ast.expr, values: dict[str, float]) -> float:
    """逐个节点做算术。拒绝属性访问、索引、任意函数和未知变量。"""
    match node:
        case ast.Constant(value=n) if type(n) in (int, float):
            result = float(n)
        case ast.Name(id=name) if name in values:
            result = values[name]
        case ast.BinOp(left=a, op=op, right=b) if type(op) in OPERATORS:
            result = OPERATORS[type(op)](number(a, values), number(b, values))
        case ast.UnaryOp(op=op, operand=a) if type(op) in OPERATORS:
            result = OPERATORS[type(op)](number(a, values))
        case ast.Call(func=ast.Name(id=name), args=args, keywords=[]) if name in FUNCTIONS:
            result = FUNCTIONS[name](*(number(a, values) for a in args))
        case _:
            raise ValueError("存在未知变量或不支持的运算")
    if not math.isfinite(result) or abs(result) > 1e100:
        raise ValueError("运算结果超出范围")
    return result


def satisfies(node: ast.expr, values: dict[str, float]) -> bool:
    match node:
        case ast.Compare(left=a, ops=[op], comparators=[b]) if type(op) in RELATIONS:
            return RELATIONS[type(op)](number(a, values), number(b, values))
        case _:
            raise ValueError("约束必须是一次数值比较")


def prepare(spec: dict):
    if set(spec) != {"start", "end", "metrics", "constraints", "objective", "direction"}:
        raise ValueError("实验定义字段与约定不符")
    start, end = spec["start"], spec["end"]
    if not (
        type(start) is type(end) is int
        and -(10**9) <= start <= end <= 10**9
        and end - start <= 5000
    ):
        raise ValueError("请给出合法的整数范围，最多枚举 5001 个值")
    metrics, constraints = spec["metrics"], spec["constraints"]
    if not isinstance(metrics, dict) or not 1 <= len(metrics) <= 12:
        raise ValueError("需要 1 到 12 个指标")
    for name in metrics:
        if not (
            name.isascii()
            and name.isidentifier()
            and name[0].isalpha()
            and len(name) <= 32
            and name not in {"x", "feasible", *FUNCTIONS}
        ):
            raise ValueError("指标名无效或冲突")
    if not isinstance(constraints, list) or len(constraints) > 8:
        raise ValueError("约束需为列表，最多 8 条")
    key, direction = spec["objective"], spec["direction"]
    if key not in metrics or direction not in ("min", "max"):
        raise ValueError("目标指标或优化方向无效")
    expressions = {name: parse(expr) for name, expr in metrics.items()}
    checks = [parse(expr) for expr in constraints]
    return expressions, checks


def solve(spec: dict) -> tuple[dict, list[dict]]:
    expressions, checks = prepare(spec)
    start, end = spec["start"], spec["end"]
    key, direction = spec["objective"], spec["direction"]
    rows = []
    for x in range(start, end + 1):
        values = {"x": x}
        for name, expr in expressions.items():
            values[name] = number(expr, values)
        # 检查所有约束，避免短路运算掩盖错误。
        feasible = all([satisfies(check, values) for check in checks])
        rows.append({**values, "feasible": feasible})
    valid = [row for row in rows if row["feasible"]]
    choose = min if direction == "min" else max
    best = choose(valid, key=lambda row: row[key], default=None)
    summary = {"total": len(rows), "feasible": len(valid), "best": best}
    if best:
        summary["ties"] = sum(row[key] == best[key] for row in valid)
        summary["first_feasible"] = valid[0]
        summary["last_feasible"] = valid[-1]
    return summary, rows


def write_csv(stream, rows: list[dict]) -> None:
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    home = Path(__file__).parent
    plan = json.loads((home / "experiment.json").read_text(encoding="utf-8"))
    report, data = solve(plan)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    with (home / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        write_csv(f, data)
