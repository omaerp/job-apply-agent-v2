"""Pure-Python 1-page executive Resume PDF generator using ReportLab."""

from __future__ import annotations

from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor("#1e3a5f")
CHARCOAL = colors.HexColor("#111827")
MUTED = colors.HexColor("#4b5563")


def render_resume_pdf_bytes(resume: dict) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.48 * inch,
        rightMargin=0.48 * inch,
        topMargin=0.40 * inch,
        bottomMargin=0.38 * inch,
    )
    usable_w = letter[0] - 0.96 * inch
    base = getSampleStyleSheet()

    st_name = ParagraphStyle("Name", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=17, leading=20, alignment=1, textColor=NAVY, spaceAfter=2)
    st_contact = ParagraphStyle("Contact", parent=base["Normal"], fontName="Helvetica", fontSize=8.8, leading=11, alignment=1, textColor=MUTED, spaceAfter=6)
    st_sec = ParagraphStyle("Sec", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9.8, leading=12, textColor=NAVY, spaceBefore=8, spaceAfter=2.5)
    st_company = ParagraphStyle("Comp", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9.6, leading=12, textColor=CHARCOAL)
    st_loc = ParagraphStyle("Loc", parent=base["Normal"], fontName="Helvetica", fontSize=9.0, leading=12, alignment=2, textColor=MUTED)
    st_role = ParagraphStyle("Role", parent=base["Normal"], fontName="Helvetica-BoldOblique", fontSize=9.1, leading=11.5, textColor=CHARCOAL)
    st_dates = ParagraphStyle("Dates", parent=base["Normal"], fontName="Helvetica-Oblique", fontSize=8.8, leading=11.5, alignment=2, textColor=MUTED)
    st_note = ParagraphStyle("Note", parent=base["Normal"], fontName="Helvetica-BoldOblique", fontSize=8.9, leading=11, textColor=NAVY, spaceBefore=1.5, spaceAfter=2.5)
    st_bullet = ParagraphStyle("Bullet", parent=base["Normal"], fontName="Helvetica", fontSize=9.1, leading=12.0, leftIndent=12, firstLineIndent=-8, textColor=CHARCOAL, spaceAfter=2.8)
    st_body = ParagraphStyle("Body", parent=base["Normal"], fontName="Helvetica", fontSize=9.1, leading=12.0, textColor=CHARCOAL, spaceAfter=2.5)

    def two_col(lp: Paragraph, rp: Paragraph) -> Table:
        t = Table([[lp, rp]], colWidths=[usable_w * 0.72, usable_w * 0.28])
        t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1), ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
        return t

    def section_hdr(title: str) -> list:
        return [Paragraph(escape(title.upper()), st_sec), HRFlowable(width="100%", thickness=0.9, color=NAVY, spaceBefore=0, spaceAfter=4)]

    story: list = [
        Paragraph(escape((resume.get("full_name") or "CANDIDATE").upper()), st_name),
        Paragraph(escape(resume.get("contact_line") or ""), st_contact),
    ]

    story.extend(section_hdr("Professional Experience"))
    for block in resume.get("experience", []):
        story.append(two_col(Paragraph(escape(block.get("company", "")), st_company), Paragraph(escape(block.get("location", "")), st_loc)))
        for r in block.get("roles", []):
            story.append(two_col(Paragraph(escape(r.get("title", "")), st_role), Paragraph(escape(r.get("dates", "")), st_dates)))
        if block.get("highlight_note"):
            story.append(Paragraph(escape(block["highlight_note"]), st_note))
        for b in block.get("bullets", []):
            story.append(Paragraph(f"&#8226;&nbsp; {escape(b)}", st_bullet))
        story.append(Spacer(1, 3))

    if resume.get("education_school"):
        story.extend(section_hdr("Education"))
        story.append(two_col(Paragraph(escape(resume["education_school"]), st_company), Paragraph(escape(resume.get("education_location", "")), st_loc)))
        if resume.get("education_degree"):
            story.append(Paragraph(escape(resume["education_degree"]), st_role))

    certs = resume.get("certifications", [])
    if certs:
        story.extend(section_hdr("Certifications & Training"))
        for c in certs:
            story.append(Paragraph(escape(c), st_body))

    story.extend(section_hdr("Skills & Languages"))
    if resume.get("skills_primary"):
        story.append(Paragraph(f"<b>Core Skills:</b> {escape(resume['skills_primary'])}", st_body))
    if resume.get("skills_tools"):
        story.append(Paragraph(f"<b>Tools &amp; Tech:</b> {escape(resume['skills_tools'])}", st_body))
    if resume.get("languages"):
        story.append(Paragraph(f"<b>Languages:</b> {escape(resume['languages'])}", st_body))

    doc.build(story)
    return buf.getvalue()
