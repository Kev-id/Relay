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
        raise RelayError("Enter a question")
    providers = Providers(load_backends())
    folder = Path(args.project) if args.project else None
    print(
        await providers.ask(
            Target(provider=args.provider, model=args.model),
            "Analyze and answer the question using native tools without modifying files. Respond in the user's language.",
            prompt,
            folder=folder,
        )
    )


def main():
    parser = argparse.ArgumentParser(prog="relay")
    parser.add_argument("--project", help="Open the specified project directory")
    actions = parser.add_subparsers(dest="command")
    actions.add_parser(
        "self-test",
        help="Run an isolated check of desktop UI, persistence, and workflow without invoking models",
    )
    actions.add_parser("models", help="List configured models and local CLI availability")
    one = actions.add_parser("ask", help="Test a single live model call")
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
            print(
                key,
                item.model or "CLI default",
                unavailable(item) or "Configured (login not verified)",
            )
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
