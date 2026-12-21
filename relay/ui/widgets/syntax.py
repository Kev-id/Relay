"""在 Qt 已解析的代码块上着色，不解析 HTML，也不改动可复制的正文。"""

from functools import lru_cache

from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor

from .. import theme

LANGUAGES = {
    "python": "python",
    "py": "python",
    "javascript": "js",
    "js": "js",
    "ts": "ts",
    "typescript": "ts",
    "bash": "bash",
    "sh": "bash",
    "shell": "bash",
    "powershell": "powershell",
    "json": "json",
    "diff": "diff",
    "sql": "sql",
    "c": "c",
    "cpp": "cpp",
    "c++": "cpp",
}


@lru_cache(maxsize=12)
def _lexer(language):
    # 显式引用内置词法器，让打包版本无需动态扫描插件目录。
    from pygments.lexers.c_cpp import CLexer, CppLexer
    from pygments.lexers.data import JsonLexer
    from pygments.lexers.diff import DiffLexer
    from pygments.lexers.javascript import JavascriptLexer, TypeScriptLexer
    from pygments.lexers.python import PythonLexer
    from pygments.lexers.shell import BashLexer, PowerShellLexer
    from pygments.lexers.sql import SqlLexer

    return {
        "python": PythonLexer,
        "js": JavascriptLexer,
        "ts": TypeScriptLexer,
        "bash": BashLexer,
        "powershell": PowerShellLexer,
        "json": JsonLexer,
        "sql": SqlLexer,
        "diff": DiffLexer,
        "c": CLexer,
        "cpp": CppLexer,
    }[language]()


@lru_cache(maxsize=100)
def _color(kind):
    from pygments.token import Comment, Generic, Keyword, Name, Number, String

    if kind in Comment:
        return theme.MUTED
    if kind in Keyword:
        return theme.VIOLET
    if kind in String or kind in Generic.Inserted:
        return theme.GREEN
    if kind in Number:
        return theme.ORANGE
    if kind in Name.Function or kind in Name.Builtin or kind in Name.Class:
        return theme.BLUE
    if kind in Generic.Deleted:
        return theme.RED
    return None


def paint(cursor: QTextCursor, start: int, language: str, source: str):
    name = LANGUAGES.get(language.lower())
    if not name or len(source) > 12_000 or any(len(s) > 1200 for s in source.splitlines()):
        return
    fmt = QTextCharFormat()
    position = start
    for _, kind, value in _lexer(name).get_tokens_unprocessed(source):
        # QTextCursor 以 UTF-16 计数。表情等非 BMP 字符会占两个位置。
        stop = position + len(value.encode("utf-16-le")) // 2
        if value and (color := _color(kind)):
            cursor.setPosition(position)
            cursor.setPosition(stop, QTextCursor.MoveMode.KeepAnchor)
            fmt.setForeground(QColor(color))
            cursor.mergeCharFormat(fmt)
        position = stop
