"""Create Word (.docx), Excel (.xlsx) and PowerPoint (.pptx) files, and read them back.
Files are only created inside allowed_folders, never overwrite, and each one is reopened to verify it."""
import json, os, re
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError
from tools.files import resolve

S = lambda d: {"type": "string", "description": d}


def _target(path, ext):
    p = resolve(path if path.lower().endswith(ext) else path + ext)
    if os.path.exists(p):
        raise ToolError(f"{p} already exists. I never overwrite files; choose another name.")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def _runs(paragraph, text):
    """**bold** and *italic* inside a line."""
    for part in re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*)", text):
        if part.startswith("**") and part.endswith("**"):
            paragraph.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            paragraph.add_run(part[1:-1]).italic = True
        elif part:
            paragraph.add_run(part)


@tool("create_word_document", "Create a Word document. content uses simple markup: lines starting with '# ', '## ', "
      "'### ' are headings, '- ' bullets, '1. ' numbered items, '| a | b |' table rows, '---' page break, "
      "**bold**, *italic*; other lines are paragraphs.",
      {"path": S("file name or path, e.g. documents/report.docx"), "title": S("document title"),
       "content": S("the text with the markup above")}, risk=CONFIRM,
      describe=lambda a: f"create the Word document {a.get('path')}")
def create_word_document(path, title, content):
    from docx import Document
    p = _target(path, ".docx")
    doc = Document()
    if title:
        doc.add_heading(title, 0)
    table_rows = []

    def flush_table():
        if table_rows:
            cols = max(len(r) for r in table_rows)
            t = doc.add_table(rows=0, cols=cols)
            t.style = "Light Grid Accent 1"
            for i, row in enumerate(table_rows):
                cells = t.add_row().cells
                for j, val in enumerate(row):
                    cells[j].text = val
                    if i == 0:
                        for r in cells[j].paragraphs[0].runs:
                            r.bold = True
            table_rows.clear()
    for raw in content.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("|") and line.strip().endswith("|"):
            cells = [c.strip() for c in line.strip()[1:-1].split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                table_rows.append(cells)
            continue
        flush_table()
        if not line.strip():
            continue
        m = re.match(r"^(#{1,3}) (.*)", line)
        if m:
            doc.add_heading(m.group(2), len(m.group(1)))
        elif line.strip() == "---":
            doc.add_page_break()
        elif re.match(r"^\s*[-*•] ", line):
            _runs(doc.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*•] ", "", line))
        elif re.match(r"^\s*\d+[.)] ", line):
            _runs(doc.add_paragraph(style="List Number"), re.sub(r"^\s*\d+[.)] ", "", line))
        else:
            _runs(doc.add_paragraph(), line)
    flush_table()
    doc.save(p)
    check = Document(p)                                   # verify by reopening
    words = sum(len(par.text.split()) for par in check.paragraphs)
    return f"Created {p}. Verified: {len(check.paragraphs)} paragraphs, {len(check.tables)} tables, about {words} words."


def _parse(value, what):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            raise ToolError(f"{what} must be JSON")
    return value


@tool("create_spreadsheet", "Create an Excel workbook. sheets is a list of {\"name\": sheet name, \"rows\": [[cells]]}; "
      "the first row is the header. Cells may be numbers, text, or formulas starting with '=' (e.g. '=SUM(B2:B9)').",
      {"path": S("file name or path, e.g. documents/budget.xlsx"),
       "sheets": {"type": "array", "items": {"type": "object"}, "description": "the sheets"}}, risk=CONFIRM,
      describe=lambda a: f"create the spreadsheet {a.get('path')}")
def create_spreadsheet(path, sheets):
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    sheets = _parse(sheets, "sheets")
    if not sheets:
        raise ToolError("no sheets given")
    p = _target(path, ".xlsx")
    wb = Workbook()
    wb.remove(wb.active)
    for sh in sheets:
        ws = wb.create_sheet(str(sh.get("name", "Sheet"))[:31])
        for row in sh.get("rows") or []:
            ws.append([c for c in row])
        if ws.max_row >= 1:
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1F4E78")
            ws.freeze_panes = "A2"
        for i, col in enumerate(ws.columns, 1):
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, width + 2))
    wb.save(p)
    check = load_workbook(p)
    info = ", ".join(f"{ws.title} ({ws.max_row} rows x {ws.max_column} columns)" for ws in check.worksheets)
    return f"Created {p}. Verified sheets: {info}."


@tool("create_presentation", "Create a PowerPoint presentation. slides is a list of {\"title\": text, \"bullets\": "
      "[text, ...], \"notes\": speaker notes}. The first slide is the title slide automatically.",
      {"path": S("file name or path, e.g. documents/talk.pptx"), "title": S("presentation title"),
       "subtitle": S("subtitle"), "slides": {"type": "array", "items": {"type": "object"}}}, risk=CONFIRM,
      required=["path", "title", "slides"], describe=lambda a: f"create the presentation {a.get('path')}")
def create_presentation(path, title, slides, subtitle=""):
    from pptx import Presentation
    from pptx.util import Pt
    slides = _parse(slides, "slides")
    p = _target(path, ".pptx")
    prs = Presentation()
    first = prs.slides.add_slide(prs.slide_layouts[0])
    first.shapes.title.text = title
    if subtitle and len(first.placeholders) > 1:
        first.placeholders[1].text = subtitle
    for s in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = str(s.get("title", ""))
        body = slide.placeholders[1].text_frame
        bullets = s.get("bullets") or []
        for i, b in enumerate(bullets):
            para = body.paragraphs[0] if i == 0 else body.add_paragraph()
            para.text = str(b)
            para.font.size = Pt(22 if len(bullets) <= 5 else 18)
        if s.get("notes"):
            slide.notes_slide.notes_text_frame.text = str(s["notes"])
    prs.save(p)
    check = Presentation(p)
    return f"Created {p}. Verified: {len(check.slides)} slides."


@tool("read_document", "Read the text of a .docx, .xlsx, .pptx, .pdf or text file.", {"path": S("file path")},
      untrusted=True)
def read_document(path):
    p = resolve(path)
    if not os.path.isfile(p):
        raise ToolError(f"file not found: {p}")
    ext = os.path.splitext(p)[1].lower()
    if ext == ".docx":
        from docx import Document
        d = Document(p)
        text = "\n".join(par.text for par in d.paragraphs)
        for t in d.tables:
            text += "\n" + "\n".join(" | ".join(c.text for c in row.cells) for row in t.rows)
    elif ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(p, data_only=True, read_only=True)
        parts = []
        for ws in wb.worksheets:
            parts.append(f"[sheet {ws.title}]")
            for row in ws.iter_rows(max_row=200, values_only=True):
                parts.append(" | ".join("" if v is None else str(v) for v in row))
        text = "\n".join(parts)
    elif ext == ".pptx":
        from pptx import Presentation
        parts = []
        for i, slide in enumerate(Presentation(p).slides, 1):
            parts.append(f"[slide {i}]")
            for shape in slide.shapes:
                if shape.has_text_frame:
                    parts.append(shape.text_frame.text)
        text = "\n".join(parts)
    elif ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ToolError("reading PDFs needs the pypdf package")
        text = "\n".join((pg.extract_text() or "") for pg in PdfReader(p).pages[:30])
    else:
        with open(p, encoding="utf-8", errors="replace") as f:
            text = f.read(12000)
    return text[:12000] or "(the document has no text)"
