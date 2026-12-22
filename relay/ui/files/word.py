"""Office Open XML 的正文、表格和 Office Math。仅访问压缩包内指定的 XML。"""

import re
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring
from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

from ...providers import RelayError

PLACEHOLDER = QT_TRANSLATE_NOOP("documents", "[Unrecognized image or embedded object")


def _tag(node):
    return node.tag.rsplit("}", 1)[-1]


def _xml(archive, name):
    root = fromstring(archive.read(name), forbid_dtd=True)
    if sum(1 for _ in root.iter()) > 240_000:
        raise RelayError(
            QCoreApplication.translate(
                "documents", "The document structure is too complex; split it and try again"
            )
        )
    return root


def _math(node):
    """常见结构转为线性公式，保留上下标、分子分母、根号、求和与矩阵边界。"""
    tag = _tag(node)
    if tag == "t":
        return node.text or ""
    if tag.endswith("Pr"):
        return ""
    values = [(_tag(child), _math(child)) for child in node]
    parts = dict(values)
    base = parts.get("e", "")
    sub = "_{" + parts["sub"] + "}" if parts.get("sub") else ""
    sup = "^{" + parts["sup"] + "}" if parts.get("sup") else ""
    if tag == "f":
        return r"\frac{" + parts.get("num", "") + "}{" + parts.get("den", "") + "}"
    if tag in {"sSub", "sSup", "sSubSup"}:
        return "{" + base + "}" + sub + sup
    if tag == "rad":
        degree = "[" + parts["deg"] + "]" if parts.get("deg") else ""
        return r"\sqrt" + degree + "{" + base + "}"
    if tag in {"nary", "d", "acc"}:
        symbols = {
            _tag(item): next(iter(item.attrib.values()), "")
            for prop in node
            if _tag(prop).endswith("Pr")
            for item in prop
        }
        if tag == "d":
            inner = symbols.get("sepChr", "|").join(text for k, text in values if k == "e")
            return symbols.get("begChr", "(") + inner + symbols.get("endChr", ")")
        if tag == "acc":
            return base + symbols.get("chr", "\u0302")
        return symbols.get("chr", "∫") + sub + sup + "{" + base + "}"
    if tag in {"m", "mr", "eqArr"}:
        items = [text for _, text in values if text]
        if tag == "mr":
            return " & ".join(items)
        return r"\begin{matrix}" + r" \\ ".join(items) + r"\end{matrix}"
    return "".join(text for _, text in values)


def _inline(node):
    tag = _tag(node)
    if tag == "t":
        return node.text or ""
    if tag in {"br", "cr"}:
        return "\n"
    if tag == "tab":
        return "\t"
    if tag == "oMath":
        return "$" + _math(node) + "$"
    if tag in {"drawing", "object", "pict"}:
        desc = next(
            (
                e.get("descr") or e.get("title")
                for e in node.iter()
                if _tag(e) == "docPr" and (e.get("descr") or e.get("title"))
            ),
            "",
        )
        if any(_tag(e) == "txbxContent" for e in node.iter()):
            return "".join(_inline(child) for child in node)
        note = QCoreApplication.translate("documents", ", note: ") + desc[:300] if desc else ""
        return QCoreApplication.translate("documents", PLACEHOLDER) + note + "]"
    if tag in {"del", "moveFrom", "instrText", "fallback", "Fallback"} or tag.endswith("Pr"):
        return ""
    text = "".join(_inline(child) for child in node)
    if tag == "r" and text:
        position = node.find("./{*}rPr/{*}vertAlign")
        if position is not None:
            value = next(iter(position.attrib.values()), "")
            if value in {"superscript", "subscript"}:
                return ("^" if value == "superscript" else "_") + "{" + text + "}"
    return text


def _blocks(parent):
    for node in parent:
        tag = _tag(node)
        if tag == "p":
            text = _inline(node).strip()
            if text:
                yield text
        elif tag == "tbl":
            for row in node.findall("./{*}tr"):
                cells = [" / ".join(_blocks(cell)) for cell in row.findall("./{*}tc")]
                if any(cells):
                    yield "| " + " | ".join(cells) + " |"
        elif tag in {"sdt", "sdtContent", "customXml", "ins", "moveTo", "footnote", "endnote"}:
            yield from _blocks(node)


def word_lines(archive: ZipFile):
    root = _xml(archive, "word/document.xml")
    body = root.find("./{*}body")
    if body is None:
        raise RelayError(
            QCoreApplication.translate("documents", "No body found in the Word document")
        )
    has_text = False
    placeholder = QCoreApplication.translate("documents", PLACEHOLDER)
    pattern = re.compile(r"\[" + re.escape(placeholder) + r"[^\]]*\]")
    for line in _blocks(body):
        if pattern.sub("", line).strip(" |"):
            has_text = True
        yield line
    if not has_text:
        raise RelayError(
            QCoreApplication.translate(
                "documents",
                "The Word body only has images or is empty; run OCR or save a text version first",
            )
        )
    for part in ("word/footnotes.xml", "word/endnotes.xml"):
        if part in archive.namelist():
            yield from _blocks(_xml(archive, part))


def slide_lines(archive: ZipFile):
    slides = sorted(
        (int(match[1]), path)
        for path in archive.namelist()
        if (match := re.fullmatch(r"ppt/slides/slide([0-9]+)\.xml", path))
    )
    for index, path in slides:
        root = _xml(archive, path)
        text = "\n".join(_inline(p) for p in root.findall(".//{*}p")).strip()
        if text:
            yield QCoreApplication.translate("documents", "[Slide {}]\n{}").format(index, text)
