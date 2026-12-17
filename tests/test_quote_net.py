from tests.conftest import csrf
from tests.test_operations import create_client


def test_net_quote_grosses_up_and_edit_keeps_single_record(user_client, app):
    cid = create_client(user_client)
    def data(price):
        return {"_csrf": csrf(user_client), "client_id": str(cid), "issue_date": "2026-10-16", "withholding_rate": "20",
                "amount_mode": "net", "description[]": ["x"], "quantity[]": ["1"], "unit_price[]": [price],
                "discount[]": ["0"], "vat[]": ["0"], "withholding[]": ["1"]}
    r = user_client.post("/quotes/new", data=data("100"))
    import json
    from app.db import get_db
    with app.app_context():
        totals = json.loads(get_db().execute("SELECT totals FROM quotes").fetchone()[0])
    assert totals["net_due_cents"] == 10000 and totals["taxable_cents"] == 12500
    page = user_client.get(r.location + "/edit").data.decode()
    assert 'value="100.00"' in page
    assert user_client.post(r.location + "/edit", data=data("200")).status_code == 302
    with app.app_context():
        rows = get_db().execute("SELECT number,totals FROM quotes").fetchall()
    assert len(rows) == 1 and json.loads(rows[0][1])["net_due_cents"] == 20000


def test_net_quote_detail_and_pdf_display_labels(user_client):
    from io import BytesIO
    from pypdf import PdfReader

    cid = create_client(user_client)
    res = user_client.post("/quotes/new", data={
        "_csrf": csrf(user_client),
        "client_id": str(cid),
        "issue_date": "2026-10-16",
        "withholding_rate": "20",
        "amount_mode": "net",
        "description[]": ["Sviluppo software"],
        "quantity[]": ["4"],
        "unit_price[]": ["50"],
        "discount[]": ["0"],
        "vat[]": ["0"],
        "withholding[]": ["1"],
    })
    assert res.status_code == 302
    detail_html = user_client.get(res.location).data.decode()

    # Detail page has simple Prezzo unitario and Totale, no redundant Imponibile when VAT is 0
    assert "Prezzo unitario" in detail_html
    assert "Totale" in detail_html
    assert "€ 62.50" in detail_html
    assert "€ 250.00" in detail_html
    assert "Totale preventivo" in detail_html
    assert "Ritenuta d'acconto (20%)" in detail_html
    assert "- € 50.00" in detail_html
    assert "Netto da corrispondere" in detail_html
    assert "€ 200.00" in detail_html
    assert "Imponibile" not in detail_html

    # PDF download is clean and professional for client: no internal gross-up notes, no redundant Imponibile
    pdf_res = user_client.get(res.location + "/pdf")
    assert pdf_res.status_code == 200
    pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf_res.data)).pages)
    assert "Prezzo unit. netto" in pdf_text
    assert "€ 62.50" in pdf_text
    assert "€ 250.00" in pdf_text
    assert "Totale preventivo" in pdf_text
    assert "Ritenuta d'acconto (20%)" in pdf_text
    assert "- € 50.00" in pdf_text
    assert "Netto da corrispondere" in pdf_text
    assert "€ 200.00" in pdf_text
    assert "Imponibile" not in pdf_text
    assert "Compenso lordo unit." not in pdf_text
    assert "Netto concordato" not in pdf_text
    assert "importo netto da corrispondere sia quello concordato" not in pdf_text
