from relay.ui.files import FileEditor


def test_file_editor_explains_unpreviewable_files(app, tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "报告.docx").write_bytes(b"PK\x03\x04\x00\x00docx")
    editor = FileEditor(root, "报告.docx")
    text = editor.edit.toPlainText()
    assert "cannot preview this file here" in text
    assert "docx" in text
    assert not editor.editable
    assert not editor.open_external.isHidden()
    editor.close()


def test_file_editor_preserves_newlines(app, tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_bytes(b"old\r\nline\r\n")
    editor = FileEditor(root, "a.txt")
    editor.edit.setPlainText("new\nline\n")
    editor.save()
    assert (root / "a.txt").read_bytes() == b"new\r\nline\r\n"
    editor.close()


def test_file_editor_refuses_pdf_and_binary(app, tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "x.pdf").write_bytes(b"%PDF-1.4 dummy")
    (root / "a.bin").write_bytes(b"a\x00b")
    pdf = FileEditor(root, "x.pdf")
    pdf.edit.setPlainText("changed")
    pdf.save()
    assert (root / "x.pdf").read_bytes() == b"%PDF-1.4 dummy"
    assert not pdf.editable
    pdf.close()
    binary = FileEditor(root, "a.bin")
    binary.edit.setPlainText("changed")
    binary.save()
    assert (root / "a.bin").read_bytes() == b"a\x00b"
    assert not binary.editable
    binary.close()
