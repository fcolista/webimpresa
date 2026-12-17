from __future__ import annotations

from io import BytesIO
import json
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .finance import hydrate_quote_line
from .branding import client_label, decode_logo
from .ui import format_date_it


def _text(value):
    return escape(str(value or ""))


def _money(cents_value):
    return f"€ {int(cents_value) / 100:,.2f}"


def _address(data, prefix=""):
    keys = ("address", "postal_code", "city", "province", "country")
    return ", ".join(str(data.get(prefix + key, "")).strip() for key in keys if data.get(prefix + key))


def _provider_paragraph(provider, styles):
    lines = []
    if provider.get("provider_name"):
        lines.append(f"<b>{_text(provider['provider_name'])}</b>")
    tax_data = [
        f"Codice fiscale: {_text(provider['provider_tax_code'])}" if provider.get("provider_tax_code") else "",
        f"Partita IVA: {_text(provider['provider_vat'])}" if provider.get("provider_vat") else "",
    ]
    lines.extend(value for value in tax_data if value)
    address = _address(provider, "provider_")
    if address:
        lines.append(_text(address))
    for label, key in (
        ("Email", "provider_email"),
        ("Telefono", "provider_phone"),
        ("PEC", "provider_pec"),
        ("Codice destinatario", "provider_recipient_code"),
    ):
        if provider.get(key):
            lines.append(f"{label}: {_text(provider[key])}")
    style = styles.get("ProviderText", styles["BodyText"])
    return Paragraph("<br/>".join(lines) or "Dati del fornitore non configurati", style)


def _payment_paragraph(provider, styles):
    lines = []
    for label, key in (
        ("Intestatario conto", "provider_account_holder"),
        ("Banca", "provider_bank_name"),
        ("IBAN", "provider_iban"),
        ("BIC / SWIFT", "provider_bic"),
    ):
        if provider.get(key):
            lines.append(f"<b>{label}:</b> {_text(provider[key])}")
    style = styles.get("PaymentText", styles["BodyText"])
    return Paragraph("<br/>".join(lines), style)


def _document_header(story, title, number, client, provider, styles, line_kind, logo_data, document):
    logo = decode_logo(provider.get("logo_data") or logo_data)
    if logo:
        image = Image(BytesIO(logo), width=42 * mm, height=20 * mm, kind="proportional")
    else:
        image = Spacer(42 * mm, 1)
    header = Table([[image, _provider_paragraph(provider, styles)]], colWidths=[46 * mm, 132 * mm])
    header.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, -1), 0.7, colors.HexColor("#d5dce5")),
    ]))
    story.extend([
        header,
        Spacer(1, 3.5 * mm),
        Paragraph(_text(title), styles["DocTitle"]),
    ])
    details = [
        f"<b>Numero:</b> {_text(number)}",
        f"<b>Data:</b> {_text(format_date_it(document.get('issue_date', '')))}",
    ]
    if line_kind == "quote" and document.get("valid_until"):
        details.append(f"<b>Valido fino al:</b> {_text(format_date_it(document['valid_until']))}")
    story.extend([
        Paragraph(" &nbsp;&nbsp;·&nbsp;&nbsp; ".join(details), styles["DocMeta"]),
        Spacer(1, 3.5 * mm),
    ])

    client_lines = []
    name = client_label(client)
    address = _address(client)
    first_line = f"<b>{_text(name)}</b>"
    if address:
        first_line += f" — {_text(address)}"
    client_lines.append(first_line)

    fiscal_parts = []
    if client.get("tax_code"):
        fiscal_parts.append(f"<b>Codice fiscale:</b> {_text(client['tax_code'])}")
    if client.get("vat_number"):
        fiscal_parts.append(f"<b>Partita IVA:</b> {_text(client['vat_number'])}")
    if fiscal_parts:
        client_lines.append(" &nbsp;&nbsp;·&nbsp;&nbsp; ".join(fiscal_parts))

    contact_parts = []
    contact_name = client.get("contact_name", "")
    contacts = client.get("contacts", [])
    if not contact_name and contacts:
        first = contacts[0]
        contact_name = " ".join(v for v in (first.get("first_name"), first.get("last_name")) if v) or first.get("name", "")
    if contact_name:
        contact_parts.append(f"<b>Referente:</b> {_text(contact_name)}")
    if client.get("pec"):
        contact_parts.append(f"<b>PEC:</b> {_text(client['pec'])}")
    if client.get("email"):
        contact_parts.append(f"<b>Email:</b> {_text(client['email'])}")
    if client.get("phone"):
        contact_parts.append(f"<b>Tel:</b> {_text(client['phone'])}")
    if contact_parts:
        client_lines.append(" &nbsp;&nbsp;·&nbsp;&nbsp; ".join(contact_parts))

    client_box = Table([
        [Paragraph("CLIENTE / COMMITTENTE", styles["ClientTitle"])],
        [Paragraph("<br/>".join(client_lines), styles["ClientText"])],
    ], colWidths=[178 * mm])
    client_box.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
    ]))
    story.extend([client_box, Spacer(1, 4 * mm)])


def _pdf(title: str, number: str, client: dict, provider: dict, lines: list[dict], totals: dict,
         line_kind: str, logo_data: str = "", signature_data: str = "", document: dict | None = None) -> bytes:
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=16 * mm, leftMargin=16 * mm,
        topMargin=13 * mm, bottomMargin=13 * mm,
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("DocTitle", parent=styles["Heading1"], fontSize=15, leading=18, textColor=colors.HexColor("#174b71"), fontName="Helvetica-Bold", spaceAfter=0))
    styles.add(ParagraphStyle("DocMeta", parent=styles["Normal"], fontSize=9.5, leading=13, textColor=colors.HexColor("#374151")))
    styles.add(ParagraphStyle("ClientTitle", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.HexColor("#174b71"), fontName="Helvetica-Bold"))
    styles.add(ParagraphStyle("ClientText", parent=styles["Normal"], fontSize=8.5, leading=11.5, textColor=colors.HexColor("#1f2937")))
    styles.add(ParagraphStyle("ProviderText", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=colors.HexColor("#1f2937")))
    styles.add(ParagraphStyle("FooterSectionTitle", parent=styles["Normal"], fontSize=9.5, leading=12, textColor=colors.HexColor("#174b71"), fontName="Helvetica-Bold"))
    styles.add(ParagraphStyle("PaymentText", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=colors.HexColor("#1f2937")))
    styles.add(ParagraphStyle("DocNote", parent=styles["Normal"], fontSize=8, leading=10.5, textColor=colors.HexColor("#4b5563"), fontName="Helvetica-Oblique"))

    story = []
    _document_header(story, title, number, client, provider, styles, line_kind, logo_data, document or {})
    document = document or {}
    gross_up = (
        line_kind == "quote"
        and json.loads(document.get("tax_config") or "{}").get("amount_mode") == "net"
        and bool(totals.get("withholding_cents", 0))
    )
    if line_kind == "quote":
        if gross_up:
            rows = [["Descrizione", "Quantità", "Netto concordato", "Compenso lordo unit.", "Totale lordo"]]
            for line in lines:
                rows.append([
                    Paragraph(_text(line["description"]), styles["BodyText"]),
                    line.get("quantity", "1"),
                    _money(line.get("entered_unit_price_cents", line.get("unit_price_cents", 0))),
                    _money(line.get("unit_price_cents", 0)),
                    _money(line.get("net_cents", 0)),
                ])
            widths = [60 * mm, 18 * mm, 32 * mm, 34 * mm, 34 * mm]
        else:
            rows = [["Descrizione", "Quantità", "Prezzo unit. netto", "Totale netto"]]
            for line in lines:
                rows.append([
                    Paragraph(_text(line["description"]), styles["BodyText"]),
                    line.get("quantity", "1"),
                    _money(line.get("unit_price_cents", 0)),
                    _money(line.get("net_cents", 0)),
                ])
            widths = [78 * mm, 20 * mm, 38 * mm, 42 * mm]
    else:
        rows = [["Descrizione", "Tipo"]]
        for line in lines:
            rows.append([
                Paragraph(_text(line["description"]), styles["BodyText"]),
                "Rimborso spese" if line.get("kind") == "expense" else "Prestazione",
            ])
        widths = [136 * mm, 42 * mm]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#174b71")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#d5dce5")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT" if line_kind == "quote" else "LEFT"),
        ("PADDING", (0, 0), (-1, -1), 4.5),
    ]))
    story.extend([table, Spacer(1, 3.5 * mm)])

    if line_kind == "quote":
        total_rows = [
            ["Imponibile", _money(totals.get("taxable_cents", 0))],
            ["IVA", _money(totals.get("vat_cents", 0))],
        ]
        if totals.get("withholding_cents", 0):
            rate = totals.get("withholding_rate_bp", 0) / 100
            total_rows.append([f"Ritenuta d'acconto ({rate:g}%)", f"- {_money(totals['withholding_cents'])}"])
        total_rows.append(["Totale preventivo", _money(totals.get("total_cents", 0))])
        if totals.get("withholding_cents", 0):
            total_rows.append(["Importo al netto della ritenuta", _money(totals.get("net_due_cents", 0))])
    else:
        total_rows = []
        for label, key in (
            ("Rimborsi spese", "expenses_cents"),
            ("Contributo previdenziale", "contribution_cents"),
            ("Imposta di bollo", "stamp_cents"),
            ("Ritenuta d'acconto", "withholding_cents"),
            ("Netto da corrispondere", "net_due_cents"),
        ):
            if key in totals:
                if key == "withholding_cents" and not totals[key]:
                    continue
                amount = _money(totals[key])
                if key == "withholding_cents":
                    rate = totals.get("withholding_rate_bp", 0) / 100
                    label = f"Ritenuta d'acconto ({rate:g}%)"
                    amount = f"- {amount}"
                total_rows.append([label, amount])
        if totals.get("services_cents") is not None:
            total_rows.insert(0, ["Compenso lordo", _money(totals["services_cents"])])

    totals_table = Table(total_rows, colWidths=[132 * mm, 46 * mm], hAlign="RIGHT")
    totals_table.setStyle(TableStyle([
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor("#174b71")),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("PADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(totals_table)

    gross_up = gross_up or (
        line_kind == "receipt" and totals.get("amount_mode") == "net"
        and bool(totals.get("withholding_cents", 0) or totals.get("contribution_cents", 0))
    )
    if gross_up:
        story.extend([
            Spacer(1, 2.5 * mm),
            Paragraph(
                "Gli importi lordi sono calcolati in modo che, dedotta la ritenuta d'acconto, "
                "l'importo netto da corrispondere sia quello concordato.",
                styles["DocNote"],
            ),
        ])
    if line_kind == "quote":
        for label, key in (
            ("Condizioni di pagamento", "payment_terms"),
            ("Note", "notes"),
            ("Condizioni commerciali", "commercial_terms"),
        ):
            if document.get(key):
                story.extend([Spacer(1, 2.5 * mm), Paragraph(f"<b>{label}:</b> {_text(document[key])}", styles["DocNote"])])

    if line_kind == "receipt":
        signature = decode_logo(provider.get("signature_data") or signature_data)
        has_payment = any(provider.get(key) for key in ("provider_account_holder", "provider_bank_name", "provider_iban", "provider_bic"))

        pay_cell = []
        if has_payment:
            pay_cell.extend([
                Paragraph("Estremi per il pagamento", styles["FooterSectionTitle"]),
                Spacer(1, 1 * mm),
                _payment_paragraph(provider, styles),
            ])

        sig_cell = []
        if signature:
            sig_cell.extend([
                Paragraph("Firma", styles["FooterSectionTitle"]),
                Spacer(1, 1.5 * mm),
                Image(BytesIO(signature), width=44 * mm, height=18 * mm, kind="proportional", hAlign="LEFT"),
            ])
        else:
            sig_cell.extend([
                Paragraph("Firma", styles["FooterSectionTitle"]),
            ])

        if pay_cell or sig_cell:
            footer_table = Table([[pay_cell or Spacer(1, 1), sig_cell or Spacer(1, 1)]], colWidths=[116 * mm, 62 * mm])
            footer_table.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))
            story.append(KeepTogether([
                Spacer(1, 4 * mm),
                footer_table,
            ]))

    doc.build(story)
    return buffer.getvalue()


def quote_pdf(quote, lines, provider=None, logo_data=""):
    hydrated = [hydrate_quote_line(dict(line)) for line in lines]
    provider_data = provider or json.loads(quote["provider_snapshot"] or "{}")
    return _pdf(
        "Preventivo", quote["number"], json.loads(quote["client_snapshot"]), provider_data,
        hydrated, json.loads(quote["totals"]), "quote", logo_data, document=dict(quote),
    )


def receipt_pdf(receipt, lines, logo_data="", signature_data=""):
    provider = json.loads(receipt["provider_snapshot"])
    return _pdf(
        "Ricevuta per prestazione occasionale", receipt["number"],
        json.loads(receipt["client_snapshot"]), provider, lines,
        json.loads(receipt["totals"]), "receipt", logo_data, signature_data, dict(receipt),
    )
