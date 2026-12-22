"""文档只读提取。仅供桌面编辑器预览，不参与 Agent 执行。"""

import io
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

from PySide6.QtCore import QCoreApplication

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
        raise RelayError(
            QCoreApplication.translate(
                "documents", "The archive is too large; split the document and try again"
            )
        )
    if any(f.flag_bits & 1 for f in files):
        raise RelayError(
            QCoreApplication.translate(
                "documents", "Save the document without encryption first"
            )
        )
    if any(f.filename.endswith(".xml") and f.file_size > MAX_XML for f in files):
        raise RelayError(
            QCoreApplication.translate(
                "documents", "The document is too large; split it and try again"
            )
        )


def _spreadsheet(data: bytes):
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        budget = 200_000
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            if (sheet.max_column or 0) > 2048:
                raise RelayError(
                    QCoreApplication.translate(
                        "documents",
                        "Too many columns; delete empty ones or export the range as CSV",
                    )
                )
            title = (
                "["
                + QCoreApplication.translate(
                    "documents", "Sheet {}, formulas shown as text"
                ).format(sheet.title)
                + "]"
            )
            for number, row in enumerate(sheet.iter_rows(values_only=True), 1):
                budget -= max(1, len(row))
                if budget < 0:
                    raise RelayError(
                        QCoreApplication.translate(
                            "documents",
                            "The workbook is too large; pick a range or export as CSV",
                        )
                    )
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
        raise RelayError(
            QCoreApplication.translate(
                "documents", "{} uses the legacy Office format; save it as {}x first"
            ).format(name, suffix)
        )
    try:
        if suffix == ".pdf":
            from pypdf import PdfReader

            pdf = PdfReader(io.BytesIO(data))
            if pdf.is_encrypted or len(pdf.pages) > 80:
                raise RelayError(
                    QCoreApplication.translate(
                        "documents", "Only unencrypted PDFs of up to 80 pages are supported"
                    )
                )
            lines = (page.extract_text() or "" for page in pdf.pages)
        else:
            lines = _office(suffix, data)
        parts = []
        length = 0
        for line in lines:
            if line.strip():
                length += len(line) + 1
                if length > MAX_TEXT + 1:
                    raise RelayError(
                        QCoreApplication.translate(
                            "documents",
                            "The body exceeds 120,000 characters; split the material",
                        )
                    )
                parts.append(line)
        if not parts:
            raise RelayError(
                QCoreApplication.translate(
                    "documents", "No text found; if this is a scan, run OCR first"
                )
            )
        return "\n".join(parts)
    except RelayError as exc:
        raise RelayError(f"{name} · {exc}") from exc
    except (BadZipFile, KeyError) as exc:
        raise RelayError(
            QCoreApplication.translate(
                "documents",
                "{} is not a valid Office document; it may be encrypted or damaged. "
                "Save it again and retry",
            ).format(name)
        ) from exc
    except Exception as exc:
        raise RelayError(
            QCoreApplication.translate(
                "documents", "Cannot read {}; check the format, encryption, or save it again"
            ).format(name)
        ) from exc


def extract(name: str, data: bytes) -> str:
    if document_kind(name):
        return read_document(name, data)
    if b"\0" in data:
        raise RelayError(
            QCoreApplication.translate(
                "documents",
                "{} is a binary file; use text, DOCX, XLSX, PPTX or a text-based PDF",
            ).format(name)
        )
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RelayError(
            QCoreApplication.translate(
                "documents", "Cannot decode {}; use UTF-8 text or a supported document format"
            ).format(name)
        ) from exc
