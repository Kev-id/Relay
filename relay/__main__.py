"""运行 python -m relay，或用 models 和 ask 从终端测试模型。"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

from .providers import Providers, RelayError, Target, load_backends, unavailable


async def ask(args):
    prompt = args.question or sys.stdin.read()
    if not prompt.strip():
        raise RelayError("请输入问题")
    providers = Providers(load_backends())
    folder = Path(args.project) if args.project else None
    print(
        await providers.ask(
            Target(provider=args.provider, model=args.model),
            "使用原生工具分析和回答问题，不修改文件。",
            prompt,
            folder=folder,
        )
    )


def main():
    parser = argparse.ArgumentParser(prog="relay")
    parser.add_argument("--project", help="打开指定的项目目录")
    actions = parser.add_subparsers(dest="command")
    actions.add_parser("self-test", help="隔离检查桌面窗口、持久化和工作流，不调用模型")
    actions.add_parser("models", help="列出已配置模型及本机可用性")
    one = actions.add_parser("ask", help="测试一次真实模型调用")
    one.add_argument("provider")
    one.add_argument("question", nargs="?")
    one.add_argument("--model", default="")
    args = parser.parse_args()
    if args.command == "self-test":
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from .application.selftest import check_desktop

        check_desktop()
    elif args.command == "models":
        for key, item in load_backends().items():
            print(key, item.model or "CLI 默认", unavailable(item) or "已配置，未验证登录")
    elif args.command == "ask":
        asyncio.run(ask(args))
    else:
        from .desktop import launch

        sys.exit(launch(args.project))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RelayError) as error:
        sys.exit(str(error))
