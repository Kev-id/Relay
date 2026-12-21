"""文档只读提取。仅供桌面编辑器预览，不参与 Agent 执行。"""

import io
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

from ...providers import RelayError

WORD = {".docx", ".docm", ".dotx"}
SHEETS = {".xlsx", ".xlsm"}
READ_ONLY = WORD | SHEETS | {".pdf", ".doc", ".xls", ".ppt", ".pptx"}
MAX_XML = 16 * 1024 * 1024
MAX_TEXT = 120_000


def document_kind(name: str) -> str:
    suffix = PurePath(name).suffix.lower()
    return suffix[1:].upper() if suffix in READ_ONLY else ""


def _check_package(archive: ZipFile):
    files = archive.infolist()
    if len(files) > 4096 or sum(f.file_size for f in files) > 64 * 1024 * 1024:
        raise RelayError("解压内容过大，请拆分文档后重试")
    if any(f.flag_bits & 1 for f in files):
        raise RelayError("请先另存为未加密的文档")
    if any(f.filename.endswith(".xml") and f.file_size > MAX_XML for f in files):
        raise RelayError("文档内容过大，请拆分后重试")


def _spreadsheet(data: bytes):
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        budget = 200_000
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            if (sheet.max_column or 0) > 2048:
                raise RelayError("工作表列数过多，请删除空列或导出所需区域为 CSV")
            title = f"[工作表 {sheet.title}，公式为原文]"
            for number, row in enumerate(sheet.iter_rows(values_only=True), 1):
                budget -= max(1, len(row))
                if budget < 0:
                    raise RelayError("工作簿过大，请选取所需行列或导出为 CSV")
                cells = [
                    "" if v is None else str(v).replace("\t", " ").replace("\n", " ")
                    for v in row
                ]
                text = "\t".join(cells).rstrip()
                if text:
                    if title:
                        yield title
                        title = ""
                    yield f"{number}\t{text}"
    finally:
        book.close()


def _office(suffix, data):
    with ZipFile(io.BytesIO(data)) as archive:
        _check_package(archive)
        if suffix in WORD:
            from .word import word_lines

            yield from word_lines(archive)
        elif suffix == ".pptx":
            from .word import slide_lines

            yield from slide_lines(archive)
        else:
            yield from _spreadsheet(data)


def read_document(name: str, data: bytes):
    suffix = PurePath(name).suffix.lower()
    if suffix in {".doc", ".xls", ".ppt"}:
        raise RelayError(f"{name} 使用旧版 Office 格式，请先另存为 {suffix}x")
    try:
        if suffix == ".pdf":
            from pypdf import PdfReader

            pdf = PdfReader(io.BytesIO(data))
            if pdf.is_encrypted or len(pdf.pages) > 80:
                raise RelayError("仅支持未加密、最多 80 页的 PDF")
            lines = (page.extract_text() or "" for page in pdf.pages)
        else:
            lines = _office(suffix, data)
        parts = []
        length = 0
        for line in lines:
            if line.strip():
                length += len(line) + 1
                if length > MAX_TEXT + 1:
                    raise RelayError("正文超过 12 万字符，请拆分材料或缩小数据范围")
                parts.append(line)
        if not parts:
            raise RelayError("没有提取到文字，若为扫描件请先做 OCR")
        return "\n".join(parts)
    except RelayError as exc:
        raise RelayError(f"{name} · {exc}") from exc
    except (BadZipFile, KeyError) as exc:
        raise RelayError(
            f"{name} 不是完整的 Office 文档，可能已加密或损坏，请另存后重试"
        ) from exc
    except Exception as exc:
        raise RelayError(f"无法读取 {name}，请检查文件格式、加密状态或重新另存") from exc


def extract(name: str, data: bytes) -> str:
    if document_kind(name):
        return read_document(name, data)
    if b"\0" in data:
        raise RelayError(f"{name} 是二进制文件，请使用文本、DOCX、XLSX、PPTX 或文字型 PDF")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RelayError(f"无法解码 {name}，请使用 UTF-8 文本或受支持的文档格式") from exc
