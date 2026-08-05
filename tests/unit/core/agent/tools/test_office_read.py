"""Unit tests for the ``office_read`` builtin tool.

Tests follow the ``test_web_fetch.py`` pattern: async ``execute`` calls against
``tmp_path`` workspace files. Test fixture Office files are created in-process
using ``python-docx``/``openpyxl``/``python-pptx`` (the same libraries
MarkItDown wraps internally).
"""
from __future__ import annotations

from pathlib import Path

from unione.core.agent.tools.office_read import OfficeReadTool
from unione.core.agent.tools.registry import ToolContext
from unione.core.agent.tools.workspace import WorkspaceResolver
from unione.infra.settings import OfficeReadSettings
from unione.models import WorkspaceConfig


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(
        workspace_id="default",
        workspace_path=tmp_path,
        session_id="s1",
    )


def _resolver() -> WorkspaceResolver:
    return WorkspaceResolver(WorkspaceConfig())


def _settings(**overrides) -> OfficeReadSettings:
    return OfficeReadSettings(**overrides)


def _text_block(result):
    blocks = result.content
    assert blocks, "ToolResult must have content blocks"
    return blocks[0].text


def _create_docx(path: Path, text: str = "Hello World") -> None:
    """Create a minimal .docx file with the given text."""
    from docx import Document

    doc = Document()
    doc.add_paragraph(text)
    doc.save(str(path))


def _create_xlsx(path: Path, cell_data: dict[tuple[int, int], str] | None = None) -> None:
    """Create a minimal .xlsx file with optional cell data."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    if cell_data:
        for (row, col), value in cell_data.items():
            ws.cell(row=row, column=col, value=value)
    else:
        ws.cell(row=1, column=1, value="Name")
        ws.cell(row=1, column=2, value="Age")
        ws.cell(row=2, column=1, value="Alice")
        ws.cell(row=2, column=2, value="30")
    wb.save(str(path))


def _create_pptx(path: Path, title: str = "Test Slide", body: str = "Content here") -> None:
    """Create a minimal .pptx file with one slide."""
    from pptx import Presentation

    prs = Presentation()
    slide_layout = prs.slide_layouts[1]  # Title and Content
    slide = prs.slides.add_slide(slide_layout)
    slide.shapes.title.text = title
    body_shape = slide.placeholders[1]
    body_shape.text = body
    prs.save(str(path))


# --- Successful conversion tests ---


async def test_office_read_converts_docx(tmp_path):
    docx_path = tmp_path / "report.docx"
    _create_docx(docx_path, "Quarterly Report Summary")
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute({"path": "report.docx", "_call_id": "c1"}, _ctx(tmp_path))
    assert result.is_error is False
    text = _text_block(result)
    assert "Quarterly Report Summary" in text


async def test_office_read_converts_xlsx(tmp_path):
    xlsx_path = tmp_path / "data.xlsx"
    _create_xlsx(xlsx_path)
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute({"path": "data.xlsx", "_call_id": "c1"}, _ctx(tmp_path))
    assert result.is_error is False
    text = _text_block(result)
    assert "Alice" in text or "Name" in text


async def test_office_read_converts_pptx(tmp_path):
    pptx_path = tmp_path / "slides.pptx"
    _create_pptx(pptx_path, title="My Presentation", body="Slide content text")
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute({"path": "slides.pptx", "_call_id": "c1"}, _ctx(tmp_path))
    assert result.is_error is False
    text = _text_block(result)
    assert "My Presentation" in text or "Slide content text" in text


# --- Unsupported extension ---


async def test_office_read_rejects_unsupported_extension(tmp_path):
    # Create a .txt file
    txt_path = tmp_path / "notes.txt"
    txt_path.write_text("just text")
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute({"path": "notes.txt", "_call_id": "c1"}, _ctx(tmp_path))
    assert result.is_error is True
    assert "unsupported" in _text_block(result).lower() or "extension" in _text_block(result).lower()


async def test_office_read_rejects_pdf_extension(tmp_path):
    pdf_path = tmp_path / "doc.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute({"path": "doc.pdf", "_call_id": "c1"}, _ctx(tmp_path))
    assert result.is_error is True


# --- Workspace boundary ---


async def test_office_read_rejects_path_outside_workspace(tmp_path):
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute(
        {"path": "/etc/passwd.docx", "_call_id": "c1"}, _ctx(tmp_path)
    )
    assert result.is_error is True
    assert "boundary" in _text_block(result).lower() or "workspace" in _text_block(result).lower()


# --- File not found ---


async def test_office_read_file_not_found(tmp_path):
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute(
        {"path": "missing.docx", "_call_id": "c1"}, _ctx(tmp_path)
    )
    assert result.is_error is True
    assert "not found" in _text_block(result).lower()


# --- Directory path ---


async def test_office_read_directory_rejected(tmp_path):
    dir_path = tmp_path / "somedir.docx"
    dir_path.mkdir()
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute(
        {"path": "somedir.docx", "_call_id": "c1"}, _ctx(tmp_path)
    )
    assert result.is_error is True
    assert "directory" in _text_block(result).lower()


# --- Empty file ---


async def test_office_read_empty_docx_returns_content(tmp_path):
    docx_path = tmp_path / "empty.docx"
    _create_docx(docx_path, "")  # valid docx, no text content
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute(
        {"path": "empty.docx", "_call_id": "c1"}, _ctx(tmp_path)
    )
    # Empty but valid docx should not error (may return empty/near-empty markdown)
    assert result.is_error is False


# --- Truncation ---


async def test_office_read_truncates_at_max_chars(tmp_path):
    docx_path = tmp_path / "big.docx"
    _create_docx(docx_path, "x" * 10_000)
    tool = OfficeReadTool(_settings(max_chars=500), _resolver())
    result = await tool.execute(
        {"path": "big.docx", "_call_id": "c1"}, _ctx(tmp_path)
    )
    assert result.is_error is False
    text = _text_block(result)
    assert "[truncated]" in text


async def test_office_read_caller_max_chars_overrides_smaller(tmp_path):
    docx_path = tmp_path / "big2.docx"
    _create_docx(docx_path, "y" * 5_000)
    tool = OfficeReadTool(_settings(max_chars=200_000), _resolver())
    result = await tool.execute(
        {"path": "big2.docx", "max_chars": 100, "_call_id": "c1"}, _ctx(tmp_path)
    )
    text = _text_block(result)
    assert "[truncated]" in text


# --- Corrupted file ---


async def test_office_read_corrupted_file_returns_error(tmp_path):
    bad_path = tmp_path / "corrupt.docx"
    # Write binary data that looks like a docx (has .docx extension)
    # but has invalid ZIP structure — should cause BadZipFile or similar
    bad_path.write_bytes(b"\x50\x4b\x03\x04" + b"\x00" * 100)
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute(
        {"path": "corrupt.docx", "_call_id": "c1"}, _ctx(tmp_path)
    )
    # MarkItDown may either return error or empty content for invalid files;
    # the key invariant is: it must NOT crash the agent loop
    # If is_error is False, the content should be empty or minimal
    if result.is_error is False:
        text = _text_block(result)
        # Corrupted file should not produce meaningful content
        assert len(text) < 100 or text.strip() == ""


# --- Tool class and side effect ---


def test_office_read_tool_class_is_read():
    assert OfficeReadTool(_settings(), _resolver()).tool_class == "read"


def test_office_read_no_side_effect():
    assert OfficeReadTool(_settings(), _resolver()).side_effect is False


# --- Missing path argument ---


async def test_office_read_rejects_missing_path(tmp_path):
    tool = OfficeReadTool(_settings(), _resolver())
    result = await tool.execute({"_call_id": "c1"}, _ctx(tmp_path))
    assert result.is_error is True
    assert "path" in _text_block(result).lower()


# --- Abort ---


async def test_office_read_aborts_on_abort_event(tmp_path):
    docx_path = tmp_path / "abort.docx"
    _create_docx(docx_path, "content")
    tool = OfficeReadTool(_settings(), _resolver())
    ctx = _ctx(tmp_path)
    ctx.abort.set()
    result = await tool.execute({"path": "abort.docx", "_call_id": "c1"}, ctx)
    assert result.is_error is True
    assert "aborted" in _text_block(result)


# --- Custom allowed_extensions ---


async def test_office_read_custom_allowed_extensions(tmp_path):
    # Create a .docx but restrict allowed_extensions to only .xlsx
    docx_path = tmp_path / "test.docx"
    _create_docx(docx_path, "text")
    tool = OfficeReadTool(_settings(allowed_extensions=[".xlsx"]), _resolver())
    result = await tool.execute(
        {"path": "test.docx", "_call_id": "c1"}, _ctx(tmp_path)
    )
    assert result.is_error is True
