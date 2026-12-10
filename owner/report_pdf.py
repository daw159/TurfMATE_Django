from functools import lru_cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.http import FileResponse
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, TableStyle


GREEN = colors.HexColor("#176b46")
DARK = colors.HexColor("#173e2e")
PALE = colors.HexColor("#edf4ef")
LINE = colors.HexColor("#d8e5dc")


@lru_cache
def body_font():
    for path in (Path("C:/Windows/Fonts/arial.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")):
        if path.is_file():
            pdfmetrics.registerFont(TTFont("TurfMateText", str(path)))
            return "TurfMateText"
    return "Helvetica"


def statement_pdf(kind, title, metadata, sections, totals, note):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=32, rightMargin=32,
                            topMargin=79, bottomMargin=45, title=title, author="TurfMate")
    normal = ParagraphStyle("Statement body", fontName=body_font(), fontSize=8.5, leading=12,
                            textColor=DARK)
    number = ParagraphStyle("Statement amount", parent=normal, alignment=TA_RIGHT)
    header = ParagraphStyle("Statement column", parent=normal, fontName="Helvetica-Bold",
                            textColor=colors.white, fontSize=8)
    subtitle = ParagraphStyle("Statement section", parent=normal, fontName="Helvetica-Bold",
                              fontSize=12, leading=16, spaceBefore=13, spaceAfter=6,
                              keepWithNext=True)
    meta = ParagraphStyle("Statement metadata", parent=normal, fontSize=10, leading=15, spaceAfter=5)
    story = []

    def paragraph(value, style=normal):
        text = "".join(character for character in str(value) if character.isprintable() or character in "\n\t")
        return Paragraph(escape(text).replace("\n", "<br/>"), style)

    def append_table(label, columns, rows):
        story.append(paragraph(label, subtitle))
        widths = []
        styles = []
        for column in columns:
            if "(PKR)" in column or "(%)" in column:
                widths.append(1.1)
                styles.append(number)
            else:
                widths.append(1.55 if column in {"Description", "Notes", "Metric", "Customer"} else 1)
                styles.append(normal)
        body = [[paragraph(value, style) for value, style in zip(row, styles)] for row in rows]
        if not body:
            story.append(paragraph("No records match these filters."))
            return
        data = [[paragraph(column, header) for column in columns], *body]
        scale = (doc.width - 12) / sum(widths)
        grid = LongTable(data, colWidths=[weight * scale for weight in widths], repeatRows=1, splitInRow=1)
        grid.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), GREEN),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), (colors.white, PALE)),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(grid)

    for label, value in metadata:
        story.append(paragraph(f"{label}  |  {value}", meta))
    if note:
        story.append(paragraph(note, meta))
    if totals:
        append_table("Statement totals", ("Metric", "Total"), totals)
    for label, columns, rows in sections:
        append_table(label, columns, rows)

    def decorate(canvas, document):
        width, height = document.pagesize
        canvas.setFillColor(DARK)
        canvas.rect(0, height - 65, width, 65, fill=1, stroke=0)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 20)
        canvas.drawString(32, height - 30, "TurfMate")
        canvas.setFont("Helvetica", 11)
        canvas.drawString(32, height - 49, title)
        canvas.setFont("Helvetica", 9)
        canvas.drawRightString(width - 32, height - 36, "REPORT STATEMENT  /  ASIA/KARACHI")
        canvas.setStrokeColor(LINE)
        canvas.line(32, 33, width - 32, 33)
        canvas.setFillColor(DARK)
        canvas.drawString(32, 19, "TurfMate  |  Owner workspace")
        canvas.drawRightString(width - 32, 19, f"Page {document.page}")

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    buffer.seek(0)
    return FileResponse(buffer, as_attachment=True, filename=f"turfmate-{kind}.pdf", content_type="application/pdf")
