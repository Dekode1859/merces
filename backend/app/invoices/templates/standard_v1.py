"""Version 1 invoice renderer. It consumes historical invoice data only."""

from functools import partial
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.doctemplate import LayoutError

from app.errors import ApiError

font_directory = Path(reportlab.__file__).parent / "fonts"
pdfmetrics.registerFont(TTFont("InvoiceBody", str(font_directory / "Vera.ttf")))
pdfmetrics.registerFont(TTFont("InvoiceBold", str(font_directory / "VeraBd.ttf")))
pdfmetrics.registerFontFamily("InvoiceBody", normal="InvoiceBody", bold="InvoiceBold")


def render_invoice(invoice, images=None) -> bytes:
    images = images or {}
    style = ParagraphStyle(
        "body", fontName="InvoiceBody", fontSize=9, leading=13, spaceAfter=5
    )
    heading = ParagraphStyle(
        "heading", parent=style, fontName="InvoiceBold", fontSize=21, leading=26
    )
    small = ParagraphStyle("small", parent=style, fontSize=8, leading=11)
    right = ParagraphStyle("right", parent=style, alignment=2)

    def paragraph(text, custom=style):
        return Paragraph(escape(str(text)).replace("\n", "<br/>"), custom)

    def party(label, data):
        address = data["address"]
        parts = [
            label,
            data["name"],
            data.get("legal_name"),
            address["line1"],
            address.get("line2"),
            " ".join(
                filter(
                    None, (address["city"], address["state"], address["postal_code"])
                )
            ),
            address["country"],
            data["contact"].get("email"),
            data["contact"].get("phone"),
        ]
        for name in ("pan", "gstin"):
            if data["tax_identifiers"].get(name):
                parts.append(f"{name.upper()}: {data['tax_identifiers'][name]}")
        return paragraph("\n".join(str(part) for part in parts if part))

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=42,
        rightMargin=42,
        topMargin=42,
        bottomMargin=42,
        title=f"Invoice {invoice['invoice_number_display']}",
        author=invoice["issuer_snapshot"]["name"],
    )
    width = A4[0] - 84
    story = [
        paragraph(f"Invoice {invoice['invoice_number_display']}", heading),
        paragraph(
            f"Issued: {invoice['issue_date']}    Currency: {invoice['currency']}    "
            f"Financial year: {invoice['financial_year']}"
        ),
        paragraph(f"Due: {invoice['due_date']}")
        if invoice["due_date"]
        else Spacer(1, 1),
        Spacer(1, 12),
    ]

    def image(purpose, max_width, max_height):
        item = images[purpose]
        scale = min(max_width / item["width"], max_height / item["height"])
        return Image(
            BytesIO(bytes(item["content"])),
            width=item["width"] * scale,
            height=item["height"] * scale,
            hAlign="LEFT",
        )

    if "logo" in images:
        story = [image("logo", 140, 60), Spacer(1, 12), *story]
    parties = Table(
        [
            [
                party("From", invoice["issuer_snapshot"]),
                party("Bill to", invoice["client_snapshot"]),
            ]
        ],
        colWidths=[width / 2, width / 2],
    )
    parties.setStyle(
        TableStyle(
            [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]
        )
    )
    story.extend([parties, Spacer(1, 16)])
    rows = [
        [
            paragraph(value, small)
            for value in ("#", "Description", "Qty / Hours", "Unit rate", "Amount")
        ]
    ]
    for line in invoice["line_items"]:
        description = line["description"]
        if line.get("sac_code"):
            description += f"\nSAC: {line['sac_code']}"
        rows.append(
            [
                paragraph(line["position"], small),
                paragraph(description),
                paragraph(line["quantity_value"], small),
                paragraph(line["unit_rate"], right),
                paragraph(line["line_total"], right),
            ]
        )
    table = Table(
        rows,
        colWidths=[25, width - 25 - 65 - 88 - 100, 65, 88, 100],
        repeatRows=1,
        splitByRow=1,
        splitInRow=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7edf3")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, 0), 0.7, colors.HexColor("#526678")),
                ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#dce3eb")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.extend([table, Spacer(1, 14)])
    closing = []
    totals = [("Subtotal", invoice["subtotal"])]
    if invoice["tax"]["enabled"]:
        totals.append((f"Tax ({invoice['tax']['rate']}%)", invoice["tax_total"]))
        for name, amount in invoice["tax_components"].items():
            if amount != "0.00":
                totals.append((name.upper(), amount))
        closing.append(
            paragraph(
                f"Place of supply: {invoice['tax']['place_of_supply']}    "
                f"Reverse charge: {'Yes' if invoice['tax']['reverse_charge'] else 'No'}"
            )
        )
    totals.append((f"Total ({invoice['currency']})", invoice["grand_total"]))
    total_table = Table(
        [[paragraph(name), paragraph(value, right)] for name, value in totals],
        colWidths=[width - 140, 140],
    )
    total_table.setStyle(
        TableStyle([("LINEABOVE", (0, -1), (-1, -1), 0.7, colors.HexColor("#526678"))])
    )
    closing.append(total_table)
    payment = invoice["issuer_snapshot"]["payment_details"]
    payment_lines = [
        f"{key.replace('_', ' ').title()}: {value}"
        for key, value in payment.items()
        if value
    ]
    if payment_lines:
        closing.extend(
            [
                Spacer(1, 16),
                paragraph("Payment details"),
                paragraph("\n".join(payment_lines)),
            ]
        )
    if invoice["notes"]:
        closing.extend([Spacer(1, 12), paragraph("Notes"), paragraph(invoice["notes"])])
    if "signature" in images:
        closing.extend(
            [Spacer(1, 12), paragraph("Signature"), image("signature", 140, 60)]
        )
    story.append(KeepTogether(closing))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("InvoiceBody", 8)
        canvas.drawString(42, 22, f"Invoice {invoice['invoice_number_display']}")
        canvas.drawRightString(A4[0] - 42, 22, f"Page {doc.page}")
        canvas.restoreState()

    try:
        document.build(
            story,
            onFirstPage=footer,
            onLaterPages=footer,
            canvasmaker=partial(Canvas, invariant=1),
        )
    except LayoutError as error:
        raise ApiError(
            503,
            "PDF_RENDER_FAILED",
            "PDF export failed. The saved invoice is unchanged; export can be retried.",
        ) from error
    return output.getvalue()
