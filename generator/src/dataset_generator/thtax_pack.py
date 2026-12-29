"""Đóng gói bộ kiểm thử cho repo chính THTax (XML HDon, PDF 2 bố cục, scan, ảnh, ca lỗi, đáp án)."""
from __future__ import annotations

import csv
import hashlib
import json
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path

import pymupdf
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from .exporters import _register_fonts, export_pdf, write_bundle
from .extended_docs import create_extended_document, render_extended_pdf
from .factory import create_sample_invoice
from .model import Party

WATERMARK = "DỮ LIỆU GIẢ LẬP - KHÔNG CÓ GIÁ TRỊ PHÁP LÝ"
OTHER_TAX_IDS = ("9977777777", "9988888888")
COLUMNS = ["file", "case", "expected", "direction", "layout", "invoice_form", "invoice_series",
           "invoice_number", "issue_date", "seller_tax_id", "buyer_tax_id", "currency",
           "net_total", "tax_total", "gross_total"]


def invoice_for(company: dict, direction: str, seed: int):
    inv = create_sample_invoice(seed, scenario="valid")
    party = Party(name=company["legal_name"], address=company.get("address", ""), tax_code=company["tax_code"])
    if direction == "incoming":
        inv.buyer = party
    else:
        inv.seller = party
    return inv


def truth(inv) -> dict:
    return {"invoice_form": inv.form_number, "invoice_series": inv.series, "invoice_number": inv.invoice_number,
            "issue_date": str(inv.issue_date), "seller_tax_id": inv.seller.tax_code,
            "buyer_tax_id": inv.buyer.tax_code, "currency": inv.currency, "net_total": str(inv.subtotal),
            "tax_total": str(inv.vat_total), "gross_total": str(inv.grand_total)}


def hdon_xml(inv) -> bytes:
    """XML theo biến thể tct-hdon-v1 mà repo chính đọc. Chưa đối chiếu với schema pháp lý."""
    def add(parent, tag, text=None):
        node = ET.SubElement(parent, tag)
        if text is not None:
            node.text = str(text)
        return node

    root = ET.Element("HDon")
    data = add(root, "DLHDon")
    head = add(data, "TTChung")
    for tag, value in (("KHMSHDon", inv.form_number), ("KHHDon", inv.series), ("SHDon", inv.invoice_number),
                       ("NLap", inv.issue_date), ("DVTTe", inv.currency)):
        add(head, tag, value)
    body = add(data, "NDHDon")
    for tag, party in (("NBan", inv.seller), ("NMua", inv.buyer)):
        node = add(body, tag)
        add(node, "Ten", party.name)
        add(node, "MST", party.tax_code)
        add(node, "DChi", party.address)
    totals = add(body, "TToan")
    add(totals, "TgTCThue", inv.subtotal)
    add(totals, "TgTThue", inv.vat_total)
    add(totals, "TgTTTBSo", inv.grand_total)
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def text_pdf(path: Path, lines: list[str], encrypt: str | None = None) -> None:
    """PDF chữ đơn giản, mỗi phần tử một dòng (reportlab để pypdf của repo chính đọc được)."""
    font, _ = _register_fonts()
    page = canvas.Canvas(str(path), pagesize=A4, invariant=1, encrypt=encrypt)
    y = 800
    page.setFont(font, 9)
    for line in [WATERMARK, *lines]:
        if y < 40:
            page.showPage()
            page.setFont(font, 9)
            y = 800
        page.drawString(40, y, line)
        y -= 20
    page.save()


def layout_b(inv, path: Path) -> None:
    d = inv.issue_date if hasattr(inv.issue_date, "year") else datetime.fromisoformat(str(inv.issue_date))
    text_pdf(path, [
        "HÓA ĐƠN GIÁ TRỊ GIA TĂNG", f"Mẫu số: {inv.form_number}", f"Ký hiệu: {inv.series}",
        f"Số: {inv.invoice_number}", f"Ngày {d.day:02d} tháng {d.month:02d} năm {d.year}",
        f"Đơn vị bán hàng: {inv.seller.name}", f"Mã số thuế: {inv.seller.tax_code}",
        f"Địa chỉ: {inv.seller.address}",
        f"Đơn vị mua hàng: {inv.buyer.name}", f"Mã số thuế: {inv.buyer.tax_code}",
        f"Địa chỉ: {inv.buyer.address}", f"Đơn vị tiền tệ: {inv.currency}",
        f"Cộng tiền hàng: {inv.subtotal:,.0f}".replace(",", "."),
        f"Tiền thuế GTGT: {inv.vat_total:,.0f}".replace(",", "."),
        f"Tổng cộng tiền thanh toán: {inv.grand_total:,.0f}".replace(",", "."),
    ])


def receipt(path: Path, layout: str, company: dict, number: int, status: str) -> None:
    ref = f"GD-{number:010d}"
    if layout == "A":
        lines = ["THÔNG BÁO TIẾP NHẬN HỒ SƠ THUẾ ĐIỆN TỬ", f"Mã giao dịch: {ref}",
                 f"Người nộp thuế: {company['legal_name']}", f"Mã số thuế: {company['tax_code']}",
                 f"Trạng thái: {status}"]
    else:
        lines = ["BIÊN NHẬN NỘP HỒ SƠ KHAI THUẾ", f"Tên người nộp: {company['legal_name']}",
                 f"MST: {company['tax_code']}", f"Số tham chiếu: {ref}", f"Kết quả: {status}"]
    text_pdf(path, lines)


def build_pack(company: dict, output_root: Path, count: int = 10, seed: int = 42) -> Path:
    """Sinh bộ kiểm thử cho một pháp nhân. Trả về thư mục; ZIP upload và ZIP đầy đủ nằm cạnh nó."""
    if count < 2:
        raise ValueError("count phải từ 2 trở lên")
    name = f"thtax-{company['id']}-seed{seed}-n{count}"
    out = Path(output_root) / name
    if out.exists():
        shutil.rmtree(out)
    files = out / "files"
    files.mkdir(parents=True)
    rows: list[dict] = []

    def path_of(rel: str) -> Path:
        path = files / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def record(rel: str, case: str, expected: str, inv=None, direction="", layout=""):
        rows.append({"file": rel, "case": case, "expected": expected, "direction": direction, "layout": layout,
                     **(truth(inv) if inv else {})})

    next_seed = iter(range(seed * 1000, seed * 1000 + 100_000))
    with tempfile.TemporaryDirectory() as tmp:
        for direction in ("incoming", "outgoing"):
            for i in range(count):
                # Mỗi nhóm dùng hóa đơn riêng để không trùng nghiệp vụ ngoài ý muốn
                inv = invoice_for(company, direction, next(next_seed))
                rel = f"xml/{direction}-{i + 1:03d}.xml"
                path_of(rel).write_bytes(hdon_xml(inv))
                record(rel, "xml", "extract", inv, direction, "tct-hdon-v1")

                for layout in ("A", "B"):
                    inv = invoice_for(company, direction, next(next_seed))
                    rel = f"pdf/{layout}-{direction}-{i + 1:03d}.pdf"
                    (export_pdf if layout == "A" else layout_b)(inv, path_of(rel))
                    record(rel, "pdf_digital", "extract", inv, direction, layout)

                inv = invoice_for(company, direction, next(next_seed))
                bundle = Path(tmp) / f"{direction}-{i}"
                write_bundle(inv, bundle)
                for source, rel, case in (
                        ("invoice_scan.pdf", f"scan/{direction}-{i + 1:03d}.pdf", "pdf_scan"),
                        ("images/page-001_blur.jpg", f"image/{direction}-{i + 1:03d}.jpg", "image_blur")):
                    shutil.copy(bundle / source, path_of(rel))
                    record(rel, case, "extract", inv, direction, "A")

    # Cặp XML + PDF của cùng một hóa đơn (ING 06)
    inv = invoice_for(company, "incoming", next(next_seed))
    path_of("pair/pair.xml").write_bytes(hdon_xml(inv))
    export_pdf(inv, path_of("pair/pair.pdf"))
    for rel in ("pair/pair.xml", "pair/pair.pdf"):
        record(rel, "related_pair", "one_canonical_record", inv, "incoming")

    shutil.copy(files / "xml/incoming-001.xml", path_of("duplicate/same-bytes.xml"))
    record("duplicate/same-bytes.xml", "duplicate", "duplicate")

    other = dict(company, tax_code=OTHER_TAX_IDS[0], legal_name="CÔNG TY KHÁC (GIẢ LẬP)")
    inv = invoice_for(other, "incoming", next(next_seed))
    inv.seller.tax_code = OTHER_TAX_IDS[1]
    path_of("entity/wrong-entity.xml").write_bytes(hdon_xml(inv))
    record("entity/wrong-entity.xml", "wrong_entity", "reject_or_flag", inv)

    for doc_layout in ("A", "B"):
        for i in range(count):
            rel = f"receipt/{doc_layout}-{i + 1:03d}.pdf"
            receipt(path_of(rel), doc_layout, company, next(next_seed), "Đã tiếp nhận" if i % 2 == 0 else "Đã chấp nhận")
            record(rel, "submission_receipt", "classify", layout=doc_layout)
    for i in range(count):
        rel = f"notice/{i + 1:03d}.pdf"
        notice = create_extended_document("tax_notice", seed=next(next_seed))
        notice.recipient_name, notice.recipient_tax_code = company["legal_name"], company["tax_code"]
        render_extended_pdf(notice, path_of(rel))
        record(rel, "tax_notice", "classify", layout="A")

    for i in range(20):
        rel = f"unknown/{i + 1:03d}.pdf"
        text_pdf(path_of(rel), ["THỰC ĐƠN TIỆC CUỐI NĂM" if i % 2 else "BIÊN BẢN HỌP NỘI BỘ", f"Bản số {i + 1}"])
        record(rel, "unknown", "needs_review")
        rel = f"mixed/{i + 1:03d}.pdf"
        with pymupdf.open(files / "pdf/A-incoming-001.pdf") as merged, \
                pymupdf.open(files / f"receipt/A-{i % count + 1:03d}.pdf") as second:
            merged.insert_pdf(second)
            merged.set_metadata({"subject": f"mixed-{i}"})
            merged.save(path_of(rel))
        record(rel, "mixed_pack", "needs_review")

    path_of("unsafe/xxe.xml").write_text(
        '<?xml version="1.0"?><!DOCTYPE HDon [<!ENTITY x SYSTEM "file:///etc/passwd">]><HDon>&x;</HDon>',
        encoding="utf-8")
    path_of("unsafe/malformed.xml").write_text("<HDon><DLHDon>", encoding="utf-8")
    path_of("unsafe/empty.pdf").write_bytes(b"")
    path_of("unsafe/fake.pdf").write_text("NOT A PDF", encoding="utf-8")
    text_pdf(path_of("unsafe/password.pdf"), ["Có mật khẩu"], encrypt="test")
    with pymupdf.open() as doc:
        for _ in range(31):
            doc.new_page()
        doc.save(path_of("unsafe/31-pages.pdf"))
    path_of("unsafe/over-20MiB.pdf").write_bytes(b"%PDF-1.4\n" + b"0" * (20 * 1024 * 1024 + 1))
    for path in sorted((files / "unsafe").iterdir()):
        record(f"unsafe/{path.name}", "unsafe", "reject_or_quarantine")

    with open(out / "expected.csv", "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    hashes = {row["file"]: hashlib.sha256((files / row["file"]).read_bytes()).hexdigest() for row in rows}
    (out / "manifest.json").write_text(json.dumps(
        {"company_tax_code": company["tax_code"], "seed": seed, "count": count, "synthetic": True,
         "files": hashes}, ensure_ascii=False, indent=2), encoding="utf-8")

    with zipfile.ZipFile(out.parent / f"{name}-upload.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for row in rows:
            archive.write(files / row["file"], row["file"])
    shutil.make_archive(str(out), "zip", root_dir=out)
    return out
