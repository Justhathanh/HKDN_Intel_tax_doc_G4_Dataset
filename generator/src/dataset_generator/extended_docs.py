import hashlib
import json
import mimetypes
import random
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .exporters import _register_fonts, export_images_and_scan_pdf, format_vn_date, money, number_to_vietnamese_words
from .factory import BUYERS, CATALOG, SELLERS
from .model import round_amount


@dataclass
class ExtendedDocument:
    document_id: str
    document_type: str
    title: str
    issue_date: str
    reference_code: str
    issuer_name: str
    issuer_tax_code: str
    issuer_address: str
    recipient_name: str
    recipient_tax_code: str
    recipient_address: str
    total_amount: Decimal
    currency: str = "VND"
    schema_verified: bool = False
    synthetic: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)
    items: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        def conv(v):
            if isinstance(v, Decimal):
                return str(v)
            if isinstance(v, dict):
                return {k: conv(x) for k, x in v.items()}
            if isinstance(v, list):
                return [conv(x) for x in v]
            return v

        return conv(asdict(self))


def create_extended_document(doc_type: str, seed: int = 42) -> ExtendedDocument:
    """Create one deterministic synthetic document from a type-specific profile.

    Standalone adjustment/replacement samples receive a synthetic source reference.
    Batch generation replaces that reference with the real generated source document.
    """
    rng = random.Random(seed)
    seller_name, seller_addr, seller_tax, _ = rng.choice(SELLERS)
    buyer_name, buyer_addr, buyer_tax = rng.choice(BUYERS)
    issue_dt = (date(2026, 7, 1) + timedelta(days=rng.randint(0, 140))).isoformat()
    issue_day = date.fromisoformat(issue_dt)
    source_day = max(date(2026, 7, 1), issue_day - timedelta(days=20))
    source_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"thtax-source-{doc_type}-{seed}"))
    doc_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"thtax-ext-{doc_type}-{seed}"))

    chosen = rng.sample(CATALOG, k=2)
    items: list[dict[str, Any]] = []
    subtotal = Decimal("0")
    for name, unit, min_price, max_price in chosen:
        quantity = Decimal(str(rng.randint(1, 4)))
        unit_price = Decimal(str(rng.randrange(min_price, max_price, 100_000)))
        line_amount = round_amount(quantity * unit_price)
        subtotal += line_amount
        items.append({
            "name": name,
            "unit": unit,
            "quantity": quantity,
            "unit_price": unit_price,
            "amount": line_amount,
        })

    sequence = f"{max(1, abs(seed) % 100_000_000):08d}"
    common = {
        "document_id": doc_id,
        "issue_date": issue_dt,
        "currency": "VND",
        "synthetic": True,
        "schema_verified": False,
    }

    if doc_type == "sales_invoice":
        return ExtendedDocument(
            **common,
            document_type=doc_type,
            title="HÓA ĐƠN BÁN HÀNG",
            reference_code=f"2C26TAA-{sequence}",
            issuer_name=seller_name,
            issuer_tax_code=seller_tax,
            issuer_address=seller_addr,
            recipient_name=buyer_name,
            recipient_tax_code=buyer_tax,
            recipient_address=buyer_addr,
            total_amount=subtotal,
            metadata={
                "form_number": "02/BH",
                "series": "2C26TAA",
                "invoice_number": sequence,
                "tax_regime": "Trực tiếp trên doanh thu",
                "tax_method": "Trực tiếp trên doanh thu",
                "payment_method": "TM/CK",
            },
            items=items,
        )

    if doc_type in {"adjustment_invoice", "replacement_invoice"}:
        is_adjustment = doc_type == "adjustment_invoice"
        vat_amount = round_amount(subtotal * Decimal("0.08"))
        total = subtotal + vat_amount
        direction = "increase" if seed % 2 else "decrease"
        unsigned_delta = subtotal + vat_amount
        signed_delta = unsigned_delta if direction == "increase" else -unsigned_delta
        reason = (
            f"Điều chỉnh {('tăng' if direction == 'increase' else 'giảm')} giá trị "
            f"theo thỏa thuận giả lập số BB-{seed}/2026"
            if is_adjustment
            else f"Thay thế toàn bộ hóa đơn gốc {sequence} do sai thông tin giả lập"
        )
        metadata = {
            "form_number": "01/GTGT",
            "series": "C26TAA",
            "invoice_number": sequence,
            "reference_invoice_number": f"{max(1, abs(seed - 1) % 100_000_000):08d}",
            "reference_series": "C26TAA",
            "reference_issue_date": source_day.isoformat(),
            "references_document_id": source_id,
            "reason": reason,
            "root_invoice_type": "vat_invoice",
            "subtotal": subtotal,
            "vat_amount": vat_amount,
            "tax_regime": "Khấu trừ",
            "scenario_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"thtax-scenario-{doc_type}-{seed}")),
        }
        if is_adjustment:
            metadata.update({
                "adjustment_direction": direction,
                "adjustment_delta_signed": signed_delta,
            })
        else:
            metadata["replacement_mode"] = "replace_entire_original"
        return ExtendedDocument(
            **common,
            document_type=doc_type,
            title="HÓA ĐƠN GTGT ĐIỀU CHỈNH" if is_adjustment else "HÓA ĐƠN GTGT THAY THẾ",
            reference_code=f"C26TAA-{sequence}",
            issuer_name=seller_name,
            issuer_tax_code=seller_tax,
            issuer_address=seller_addr,
            recipient_name=buyer_name,
            recipient_tax_code=buyer_tax,
            recipient_address=buyer_addr,
            total_amount=total,
            metadata=metadata,
            items=items,
        )

    if doc_type == "state_budget_payment":
        amount = Decimal(str(rng.randrange(5_000_000, 30_000_000, 500_000)))
        payment_line = {
            "content": "Thuế giá trị gia tăng hàng sản xuất, kinh doanh trong nước",
            "chapter_code": "754",
            "sub_item_code": "1701",
            "tax_period": "Q3/2026",
            "amount": amount,
        }
        return ExtendedDocument(
            **common,
            document_type=doc_type,
            title="GIẤY NỘP TIỀN VÀO NGÂN SÁCH NHÀ NƯỚC",
            reference_code=f"GNT-{sequence}",
            issuer_name="KHO BẠC NHÀ NƯỚC TP. HỒ CHÍ MINH (DỮ LIỆU GIẢ LẬP)",
            issuer_tax_code="9900000001",
            issuer_address="Đơn vị Kho bạc giả lập, TP. Hồ Chí Minh",
            recipient_name=buyer_name,
            recipient_tax_code=buyer_tax,
            recipient_address=buyer_addr,
            total_amount=amount,
            metadata={
                "form_code": "02",
                "form_symbol": "C1-02/NS",
                "taxpayer_name": buyer_name,
                "taxpayer_tax_code": buyer_tax,
                "taxpayer_address": buyer_addr,
                "payment_date": issue_dt,
                "authorized_payer_name": buyer_name,
                "authorized_payer_address": buyer_addr,
                "treasury_name": "Kho bạc Nhà nước TP. Hồ Chí Minh (giả lập)",
                "treasury_account": "7111.0.1056789",
                "beneficiary_account": "7111.0.1056789",
                "receiving_agency": "Cơ quan Thuế quản lý (giả lập)",
                "payment_method": "Chuyển khoản",
                "bank_name": "Ngân hàng mẫu",
                "chapter_code": "754",
                "sub_item_code": "1701",
                "tax_period": "Q3/2026",
                "payment_lines": [payment_line],
                "amount_in_words": number_to_vietnamese_words(int(amount)),
                "payment_order_number": f"UNC-{sequence}",
            },
            items=[{
                "name": payment_line["content"],
                "unit": "Khoản",
                "quantity": Decimal("1"),
                "unit_price": amount,
                "amount": amount,
            }],
        )

    if doc_type == "tax_notice":
        tax_amount = Decimal(str(rng.randrange(2_000_000, 15_000_000, 200_000)))
        penalty_amount = Decimal(str(rng.randrange(0, 500_000, 50_000)))
        late_amount = Decimal(str(rng.randrange(0, 300_000, 50_000)))
        total_due = tax_amount + penalty_amount + late_amount
        obligations = [
            {
                "obligation_type": "Thuế thu nhập doanh nghiệp tạm nộp",
                "tax_period": "Q3/2026",
                "amount": tax_amount,
            },
            {
                "obligation_type": "Tiền phạt",
                "tax_period": "Q3/2026",
                "amount": penalty_amount,
            },
            {
                "obligation_type": "Tiền chậm nộp",
                "tax_period": "Q3/2026",
                "amount": late_amount,
            },
        ]
        return ExtendedDocument(
            **common,
            document_type=doc_type,
            title="THÔNG BÁO NGHĨA VỤ THUẾ",
            reference_code=f"01/NVT-{sequence}",
            issuer_name="CƠ QUAN THUẾ QUẢN LÝ (DỮ LIỆU GIẢ LẬP)",
            issuer_tax_code="9900000002",
            issuer_address="Địa chỉ cơ quan thuế giả lập",
            recipient_name=buyer_name,
            recipient_tax_code=buyer_tax,
            recipient_address=buyer_addr,
            total_amount=total_due,
            metadata={
                "notice_code": "01/NVT",
                "notice_number": sequence,
                "notice_type": "Thông báo nghĩa vụ thuế",
                "deadline_date": (issue_day + timedelta(days=30)).isoformat(),
                "content": "Thông báo nghĩa vụ thuế giả lập theo các khoản nghĩa vụ được liệt kê; không phải thông báo do cơ quan thuế phát hành.",
                "tax_obligations": obligations,
                "overpaid_amount": Decimal("0"),
                "penalty_amount": penalty_amount,
                "late_payment_amount": late_amount,
                "contact": "Bộ phận hỗ trợ giả lập",
            },
            items=[{
                "name": item["obligation_type"],
                "unit": "Khoản",
                "quantity": Decimal("1"),
                "unit_price": item["amount"],
                "amount": item["amount"],
            } for item in obligations if item["amount"] > 0],
        )

    if doc_type == "fee_receipt":
        fee_amount = Decimal("500000")
        return ExtendedDocument(
            **common,
            document_type=doc_type,
            title="BIÊN LAI ĐIỆN TỬ THU PHÍ, LỆ PHÍ",
            reference_code=f"EBL02-{issue_dt[2:4]}TAA-{sequence}",
            issuer_name="ĐƠN VỊ THU PHÍ, LỆ PHÍ (DỮ LIỆU GIẢ LẬP)",
            issuer_tax_code="9900000003",
            issuer_address="Địa chỉ đơn vị thu giả lập, TP. Hồ Chí Minh",
            recipient_name=buyer_name,
            recipient_tax_code=buyer_tax,
            recipient_address=buyer_addr,
            total_amount=fee_amount,
            metadata={
                "template_code": "EBL02",
                "display_form_code": "01/PLPĐT",
                "serial": f"{issue_dt[2:4]}TAA",
                "receipt_number": sequence,
                "revenue_type": "Lệ phí cấp giấy chứng nhận đăng ký kinh doanh (mẫu giả lập)",
                "amount_in_words": number_to_vietnamese_words(int(fee_amount)),
                "payment_method": "Chuyển khoản",
                "collection_authority": "Đơn vị được giao thu (giả lập)",
            },
            items=[{
                "name": "Lệ phí cấp giấy chứng nhận đăng ký kinh doanh (mẫu giả lập)",
                "unit": "Lần",
                "quantity": Decimal("1"),
                "unit_price": fee_amount,
                "amount": fee_amount,
            }],
        )

    if doc_type == "pit_withholding":
        taxable_income = Decimal("35000000")
        compulsory_insurance = Decimal("0")
        charitable = Decimal("0")
        withheld_tax = Decimal("3500000")
        return ExtendedDocument(
            **common,
            document_type=doc_type,
            title="CHỨNG TỪ KHẤU TRỪ THUẾ THU NHẬP CÁ NHÂN",
            reference_code=f"CT{issue_dt[2:4]}AA-{sequence}",
            issuer_name=seller_name,
            issuer_tax_code=seller_tax,
            issuer_address=seller_addr,
            recipient_name="NGUYỄN VĂN MẪU (CÁ NHÂN GIẢ LẬP)",
            recipient_tax_code="9988776655",
            recipient_address="Địa chỉ cá nhân giả lập, TP. Hồ Chí Minh",
            total_amount=withheld_tax,
            metadata={
                "template_code": "03/TNCN",
                "serial": f"CT{issue_dt[2:4]}AA",
                "certificate_number": sequence,
                "payment_date": issue_dt,
                "taxable_income": taxable_income,
                "compulsory_insurance": compulsory_insurance,
                "charitable_contributions": charitable,
                "withheld_tax": withheld_tax,
                "income_type": "Thu nhập từ tiền lương, tiền công",
                "income_period": f"Tháng {issue_day.month:02d}/{issue_day.year}",
                "individual_phone": "0900000000",
                "nationality": "Việt Nam",
                "citizen_id": f"{max(1, abs(seed) % 10**12):012d}",
            },
            items=[{
                "name": "Thuế thu nhập cá nhân đã khấu trừ",
                "unit": "Kỳ",
                "quantity": Decimal("1"),
                "unit_price": withheld_tax,
                "amount": withheld_tax,
            }],
        )

    raise ValueError(f"No extended generator is registered for document type: {doc_type}")

def render_extended_pdf(doc: ExtendedDocument, path: Path):
    reg_font, bold_font = _register_fonts()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ExtTitle", parent=styles["Title"], fontName=bold_font, fontSize=13, leading=17, alignment=1, textColor=colors.HexColor("#1a365d"))
    wm_style = ParagraphStyle("ExtWM", parent=styles["BodyText"], fontName=bold_font, fontSize=8, leading=11, alignment=1, textColor=colors.red)
    normal = ParagraphStyle("ExtNorm", parent=styles["BodyText"], fontName=reg_font, fontSize=9.5, leading=14)
    cell_l = ParagraphStyle("ExtCellL",parent=normal, fontSize=9.5,leading=13, alignment=0,)
    cell_c = ParagraphStyle("ExtCellC", parent=normal, fontSize=9.5, leading=13, alignment=1,)
    cell_r = ParagraphStyle("ExtCellR", parent=normal, fontSize=9.5, leading=13, alignment=2,)
 
    story = [
        Paragraph(f"<b>{doc.title}</b>", title_style),
    ]

    if doc.document_type in {"sales_invoice", "adjustment_invoice", "replacement_invoice"}:
        identity_parts = (
            ("Mẫu số", doc.metadata.get("form_number")),
            ("Ký hiệu", doc.metadata.get("series")),
            ("Số hóa đơn", doc.metadata.get("invoice_number")),
        )
        identity_markup = " &nbsp;|&nbsp; ".join(
            f"<b>{label}:</b> {value}"
            for label, value in identity_parts
            if value not in (None, "")
        )
        header_text = (
            f"{format_vn_date(doc.issue_date)}"
            f"<br/>{identity_markup}"
            f"<br/><b>Số tham chiếu:</b> {doc.reference_code}"
        )
    elif doc.document_type == "pit_withholding":
        header_text = (
            f"{format_vn_date(doc.issue_date)}"
            f"<br/><b>Mẫu:</b> {doc.metadata['template_code']}"
            f" &nbsp;|&nbsp; <b>Ký hiệu:</b> {doc.metadata['serial']}"
            f" &nbsp;|&nbsp; <b>Số:</b> {doc.metadata['certificate_number']}"
        )
    elif doc.document_type == "fee_receipt":
        header_text = (
            f"{format_vn_date(doc.issue_date)}"
            f"<br/><b>Mẫu:</b> {doc.metadata['display_form_code']}"
            f" &nbsp;|&nbsp; <b>Ký hiệu:</b> {doc.metadata['serial']}"
            f" &nbsp;|&nbsp; <b>Số biên lai:</b> {doc.metadata['receipt_number']}"
        )
    elif doc.document_type == "state_budget_payment":
        header_text = (
            f"{format_vn_date(doc.issue_date)}"
            f"<br/><b>Mẫu số:</b> {doc.metadata['form_code']}"
            f" &nbsp;|&nbsp; <b>Ký hiệu:</b> {doc.metadata['form_symbol']}"
            f" &nbsp;|&nbsp; <b>Số giấy nộp tiền:</b> {doc.reference_code}"
        )
    elif doc.document_type == "tax_notice":
        header_text = (
            f"{format_vn_date(doc.issue_date)}"
            f"<br/><b>Mẫu số:</b> {doc.metadata['notice_code']}"
            f" &nbsp;|&nbsp; <b>Số thông báo:</b> {doc.metadata['notice_number']}"
        )
    else:
        header_text = (
            f"{format_vn_date(doc.issue_date)}"
            f" &nbsp;|&nbsp; Số tham chiếu: {doc.reference_code}"
        )

    story.extend([
        Paragraph(header_text + f"<br/><b>Đơn vị tiền tệ:</b> {doc.currency}", cell_c),
        Spacer(1, 2 * mm),
        Paragraph("DỮ LIỆU GIẢ LẬP - KHÔNG CÓ GIÁ TRỊ PHÁP LÝ", wm_style),
        Spacer(1, 3 * mm),
    ])

    # Khối tham chiếu riêng cho Hóa đơn điều chỉnh / thay thế
    if doc.document_type in ("adjustment_invoice", "replacement_invoice"):
        ref_box = Table(
            [[Paragraph(
                f"<b>Hóa đơn gốc:</b> {doc.metadata.get('reference_series', '')}-"
                f"{doc.metadata.get('reference_invoice_number', '')}"
                f"<br/><b>Ngày hóa đơn gốc:</b> "
                f"{format_vn_date(doc.metadata.get('reference_issue_date', doc.issue_date))}"
                f"<br/><b>Mã tài liệu gốc:</b> {doc.metadata.get('references_document_id', '')}"
                f"<br/><b>Lý do:</b> {doc.metadata.get('reason', '')}",
                normal,
            )]],
            colWidths=[180 * mm],
        )
        ref_box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#dd6b20")), ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fffaf0")), ("PADDING", (0, 0), (-1, -1), 5)]))
        story.extend([ref_box, Spacer(1, 3 * mm)])

    # Thông tin các bên
    tax_issuer = f"<b>Mã số thuế:</b> {doc.issuer_tax_code}<br/>" if doc.issuer_tax_code else ""
    tax_recip = f"<b>Mã số thuế:</b> {doc.recipient_tax_code}<br/>" if doc.recipient_tax_code else ""
    meta_line = ""
    if doc.document_type == "sales_invoice":
        meta_line = (
            f"<br/><b>Phương pháp tính thuế:</b> {doc.metadata['tax_method']}"
            f" &nbsp;|&nbsp; <b>Thanh toán:</b> {doc.metadata['payment_method']}"
        )
    elif doc.document_type == "adjustment_invoice":
        meta_line = (
            f"<br/><b>Chiều điều chỉnh:</b> {doc.metadata['adjustment_direction']}"
            f" &nbsp;|&nbsp; <b>Hóa đơn gốc:</b> {doc.metadata['root_invoice_type']}"
        )
    elif doc.document_type == "replacement_invoice":
        meta_line = (
            f"<br/><b>Phương thức:</b> Thay thế toàn bộ hóa đơn gốc"
            f" &nbsp;|&nbsp; <b>Loại hóa đơn gốc:</b> {doc.metadata['root_invoice_type']}"
        )
    elif doc.document_type == "state_budget_payment":
        meta_line = (
            f"<br/><b>Người nộp:</b> {doc.metadata['taxpayer_name']}"
            f"<br/><b>MST:</b> {doc.metadata['taxpayer_tax_code']}"
            f"<br/><b>Ngày nộp:</b> {format_vn_date(doc.metadata['payment_date'])}"
            f" &nbsp;|&nbsp; <b>Kho bạc:</b> {doc.metadata['treasury_name']}"
            f"<br/><b>Tài khoản Kho bạc:</b> {doc.metadata['treasury_account']}"
            f" &nbsp;|&nbsp; <b>Chương:</b> {doc.metadata['chapter_code']}"
            f" &nbsp;|&nbsp; <b>Tiểu mục:</b> {doc.metadata['sub_item_code']}"
            f" &nbsp;|&nbsp; <b>Kỳ thuế:</b> {doc.metadata['tax_period']}"
            f"<br/><b>Phương thức:</b> {doc.metadata['payment_method']}"
        )
    elif doc.document_type == "tax_notice":
        meta_line = (
            f"<br/><b>Mã thông báo:</b> {doc.metadata['notice_code']}"
            f" &nbsp;|&nbsp; <b>Hạn nộp:</b> {format_vn_date(doc.metadata['deadline_date'])}"
            f"<br/><b>Nội dung:</b> {doc.metadata['content']}"
        )
    elif doc.document_type == "fee_receipt":
        meta_line = (
            f"<br/><b>Ký hiệu mẫu:</b> {doc.metadata['template_code']}"
            f" &nbsp;|&nbsp; <b>Mẫu hiển thị:</b> {doc.metadata['display_form_code']}"
            f" &nbsp;|&nbsp; <b>Ký hiệu:</b> {doc.metadata['serial']}"
            f" &nbsp;|&nbsp; <b>Số biên lai:</b> {doc.metadata['receipt_number']}"
            f"<br/><b>Khoản thu:</b> {doc.metadata['revenue_type']}"
        )
    elif doc.document_type == "pit_withholding":
        meta_line = (
            f"<br/><b>Mẫu chứng từ:</b> {doc.metadata['template_code']}"
            f" &nbsp;|&nbsp; <b>Ký hiệu:</b> {doc.metadata['serial']}"
            f" &nbsp;|&nbsp; <b>Số chứng từ:</b> {doc.metadata['certificate_number']}"
            f"<br/><b>Loại thu nhập:</b> {doc.metadata['income_type']}"
            f" &nbsp;|&nbsp; <b>Kỳ trả:</b> {doc.metadata['income_period']}"
            f"<br/><b>Thu nhập chịu thuế:</b> {money(doc.metadata['taxable_income'])} VND"
            f" &nbsp;|&nbsp; <b>Bảo hiểm bắt buộc:</b> {money(doc.metadata['compulsory_insurance'])} VND"
            f" &nbsp;|&nbsp; <b>Khoản từ thiện:</b> {money(doc.metadata['charitable_contributions'])} VND"
            f" &nbsp;|&nbsp; <b>Thuế đã khấu trừ:</b> {money(doc.metadata['withheld_tax'])} VND"
            f"<br/><b>Điện thoại:</b> {doc.metadata['individual_phone']}"
            f" &nbsp;|&nbsp; <b>Quốc tịch:</b> {doc.metadata.get('nationality', '')}"
            f" &nbsp;|&nbsp; <b>Số định danh:</b> {doc.metadata.get('citizen_id', '')}"
        )

    party_tbl = Table(
        [
            [Paragraph(f"<b>Đơn vị phát hành / Người bán:</b> {doc.issuer_name}<br/>{tax_issuer}<b>Địa chỉ:</b> {doc.issuer_address}", normal)],
            [Paragraph(f"<b>Đơn vị nhận / Người nộp / Người mua:</b> {doc.recipient_name}<br/>{tax_recip}<b>Địa chỉ:</b> {doc.recipient_address}{meta_line}", normal)],
        ],
        colWidths=[180 * mm],
    )
    party_tbl.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#718096")), ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e0")), ("PADDING", (0, 0), (-1, -1), 5)]))
    story.extend([party_tbl, Spacer(1, 3 * mm)])

    # Bảng nội dung chi tiết (6 cột, không tách VAT như hóa đơn GTGT)
    rows = [["STT", "Nội dung hàng hóa, dịch vụ / khoản nộp", "ĐVT", "SL", "Đơn giá / Mức thu", "Thành tiền"]]
    for idx, it in enumerate(doc.items, 1):
        rows.append([
            Paragraph(str(idx), cell_c),
            Paragraph(it["name"], cell_l),
            Paragraph(it["unit"], cell_c),
            Paragraph(str(it["quantity"]), cell_r),
            Paragraph(money(it["unit_price"]), cell_r),
            Paragraph(money(it["amount"]), cell_r),
        ])
    summary_start = len(rows)
    if doc.document_type in {"adjustment_invoice", "replacement_invoice"} and doc.metadata.get("vat_amount") is not None:
        subtotal = doc.metadata.get("subtotal", doc.total_amount - Decimal(str(doc.metadata["vat_amount"])))
        rows.append([Paragraph(f"<b>Tổng tiền hàng:</b> {money(subtotal)}", cell_r), "", "", "", "", ""])
        rows.append([Paragraph(f"<b>Tổng tiền thuế GTGT:</b> {money(doc.metadata['vat_amount'])}", cell_r), "", "", "", "", ""])
    # Span starts at column zero, so the label has to be in that cell.
    rows.append([Paragraph(f"<b>Tổng tiền thanh toán:</b> {money(doc.total_amount)}", cell_r), "", "", "", "", ""])

    tbl = Table(rows, colWidths=[12 * mm, 76 * mm, 16 * mm, 14 * mm, 30 * mm, 32 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), reg_font),
        ("FONTNAME", (0, 0), (-1, 0), bold_font),
        ("FONTNAME", (0, -1), (-1, -1), bold_font),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#edf2f7")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#718096")),
        *[("SPAN", (0, row), (5, row)) for row in range(summary_start, len(rows))],
        ("ALIGN", (0, summary_start), (5, -1), "RIGHT"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([tbl, Spacer(1, 3 * mm)])

    words = doc.metadata.get("amount_in_words") or number_to_vietnamese_words(int(doc.total_amount))
    story.append(Paragraph(f"<b>Số tiền viết bằng chữ:</b> <i>{words}</i>", normal))
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(
        "CHỮ KÝ SỐ / MÃ XÁC THỰC: KHÔNG ĐƯỢC TẠO - TÀI LIỆU CHỈ DÙNG KIỂM THỬ",
        wm_style,
    ))

    pdf_doc = SimpleDocTemplate(str(path), pagesize=A4, rightMargin=15 * mm, leftMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    pdf_doc.build(story)


def write_extended_bundle(doc: ExtendedDocument, out_dir: Path, seed: int = 42, generator_version: str = "0.2.0"):
    from .extended_validation import validate_extended_document

    validation_errors = validate_extended_document(doc)
    if validation_errors:
        raise ValueError(
            f"Cannot write invalid {doc.document_type} bundle: "
            + "; ".join(validation_errors)
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "canonical.json").write_text(json.dumps(doc.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    pdf_path = out_dir / "document.pdf"
    render_extended_pdf(doc, pdf_path)
    export_images_and_scan_pdf(pdf_path, out_dir, seed=seed)

    
    document_data = doc.to_dict()

    def gt_field(value):
        return {
            "displayed": value if value is not None else "",
            "normalized": value if value is not None else "",
            "present": value is not None and value != "",
        }

    from .registry import get_document_type

    spec = get_document_type(doc.document_type)

    def resolve_schema_path(path: str):
        value: Any = doc
        for part in path.split("."):
            value = value.get(part) if isinstance(value, dict) else getattr(value, part, None)
            if value is None:
                break
        return value

    def json_safe(value: Any):
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, dict):
            return {key: json_safe(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [json_safe(item) for item in value]
        return value

    schema_fields = {}
    for schema_field in (*spec.required_fields, *spec.optional_fields, *spec.conditional_fields):
        paths = spec.model_paths_for(schema_field)
        if not paths:
            continue
        raw_values = {path: resolve_schema_path(path) for path in paths}
        values = {path: json_safe(value) for path, value in raw_values.items()}
        normalized = next(iter(values.values())) if len(values) == 1 else values
        schema_fields[schema_field] = {
            "displayed": normalized,
            "normalized": normalized,
            "present": all(value is not None and value != "" for value in raw_values.values()),
            "source_paths": list(paths),
        }

    gt = {
        "document_id": doc.document_id,
        "document_type": doc.document_type,
        "document_label": "core_synthetic",
        "generator_status": spec.status,
        "in_mvp": spec.in_mvp,
        "legal_profile_id": spec.legal_profile_id,
        "legal_profile_status": spec.legal_profile_status,
        "schema_verified": False,
        "xml_schema_verified": spec.xml_schema_verified,
        "digital_signature_created": False,
        "registry_status": spec.status,
        "fields": {
            **schema_fields,
            "form_number": gt_field(doc.metadata.get("form_number")),
            "series": gt_field(doc.metadata.get("series")),
            "invoice_number": gt_field(doc.metadata.get("invoice_number")),
            "reference_code": gt_field(doc.reference_code),
            "issue_date": {
                "displayed": format_vn_date(doc.issue_date),
                "normalized": doc.issue_date,
                "present": True,
            },
            "issuer.name": gt_field(doc.issuer_name),
            "issuer.tax_code": gt_field(doc.issuer_tax_code),
            "issuer.address": gt_field(doc.issuer_address),
            "recipient.name": gt_field(doc.recipient_name),
            "recipient.tax_code": gt_field(doc.recipient_tax_code),
            "recipient.address": gt_field(doc.recipient_address),
            "totals.total_amount": {
                "displayed": money(doc.total_amount),
                "normalized": str(doc.total_amount),
                "present": True,
            },
        },
        "line_items": document_data["items"],
        "relationships": {
            key: document_data["metadata"][key]
            for key in (
                "scenario_id",
                "role",
                "references_document_id",
                "reference_invoice_number",
                "reference_series",
                "reference_issue_date",
                "root_invoice_type",
                "replacement_mode",
                "scenario_expected",
                "adjustment_direction",
                "adjustment_delta_signed",
            )
            if key in document_data["metadata"]
        },
    }

    (out_dir / "ground_truth.json").write_text(
        json.dumps(gt, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


    artifacts = {}
    for p in sorted(out_dir.rglob("*")):
        if p.is_file() and p.name != "manifest.json":
            rel_path = p.relative_to(out_dir).as_posix()
            mime, _ = mimetypes.guess_type(p.name)
            artifacts[rel_path] = {
                "mime_type": mime or "application/octet-stream",
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                "bytes": p.stat().st_size,
            }

    manifest = {
        "dataset_id": next(
    (
        parent.parent.name
        for parent in out_dir.parents
        if parent.name == "documents"
    ),
    out_dir.parent.name,
),
        "document_id": doc.document_id,
        "document_type": doc.document_type,
        "generator_version": generator_version,
        "schema_verified": False,
        "xml_schema_version": None,
        "xml_schema_verified": spec.xml_schema_verified,
        "generator_status": spec.status,
        "in_mvp": spec.in_mvp,
        "legal_profile_id": spec.legal_profile_id,
        "legal_profile_status": spec.legal_profile_status,
        "digital_signature_created": False,
        "thtax_core_contract_version": "1.0.0",
        "synthetic": True,
        "seed": seed,
        "artifacts": artifacts,
        "validation_status": "core_synthetic_passed",
        "validation_level": "field_and_domain_contract",
        "validation_errors": [],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")