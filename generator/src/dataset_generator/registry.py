from dataclasses import dataclass
from typing import Literal

SupportStatus = Literal[
    "planned",
    "in_progress",
    "supported",
    "unsupported",
    "needs_review",
]

GeneratorModel = Literal[
    "canonical_invoice",
    "extended_document",
    "none",
]


@dataclass(frozen=True)
class DocumentTypeSpec:
    type_key: str
    display_name: str
    category: str
    description: str
    status: SupportStatus
    in_mvp: bool
    required_fields: tuple[str, ...] = ()
    optional_fields: tuple[str, ...] = ()
    conditional_fields: tuple[str, ...] = ()
    model_kind: GeneratorModel = "extended_document"
    model_field_map: tuple[tuple[str, tuple[str, ...]], ...] = ()
    unmapped_required_fields: tuple[str, ...] = ()
    legal_profile_id: str = "synthetic-reference-profile"
    legal_profile_status: str = "reference_profile"
    xml_profile_id: str = "thtax-synthetic-internal-v1"
    xml_schema_verified: bool = False
    signature_mode: str = "synthetic_placeholder_only"

    def model_paths_for(self, field_name: str) -> tuple[str, ...]:
        return dict(self.model_field_map).get(field_name, ())

    def is_field_mapped(self, field_name: str) -> bool:
        return bool(self.model_paths_for(field_name))


DOCUMENT_TYPE_REGISTRY: dict[str, DocumentTypeSpec] = {
    "vat_invoice": DocumentTypeSpec(
        type_key="vat_invoice",
        display_name="Hóa đơn Giá trị gia tăng",
        category="tax_invoice",
        description="Hóa đơn GTGT giả lập thuộc Core/Pilot. Không phát hành hóa đơn thật, mã cơ quan thuế hoặc chữ ký số thật.",
        status="supported",
        in_mvp=True,
        model_kind="canonical_invoice",
        legal_profile_id="ND254-2026-ARTICLE-10",
        legal_profile_status="field_profile_documented",
        required_fields=("template_code", "serial", "invoice_number", "issue_date", "seller", "buyer", "items", "subtotal", "vat_amount", "grand_total", "currency"),
        optional_fields=("payment_method", "buyer_email", "note"),
        conditional_fields=("buyer_tax_code", "vat_breakdown_by_rate"),
        model_field_map=(
            ("template_code", ("form_number",)),
            ("serial", ("series",)),
            ("invoice_number", ("invoice_number",)),
            ("issue_date", ("issue_date",)),
            ("seller", ("seller.name", "seller.address", "seller.tax_code")),
            ("buyer", ("buyer.name", "buyer.address", "buyer.tax_code")),
            ("items", ("lines",)),
            ("subtotal", ("subtotal",)),
            ("vat_amount", ("vat_total",)),
            ("grand_total", ("grand_total",)),
            ("currency", ("currency",)),
            ("payment_method", ("payment_method",)),
            ("buyer_email", ("buyer.email",)),
            ("buyer_tax_code", ("buyer.tax_code",)),
        ),
    ),
    "sales_invoice": DocumentTypeSpec(
        type_key="sales_invoice",
        display_name="Hóa đơn Bán hàng",
        category="tax_invoice",
        description="Hóa đơn bán hàng mẫu 02/BH cho phương pháp tính thuế GTGT trực tiếp; đầu ra PDF và XML nội bộ từ một canonical record.",
        status="supported",
        in_mvp=True,
        legal_profile_id="TT91-2026-APPENDIX-V-02-BH",
        legal_profile_status="display-profile-documented",
        required_fields=("template_code", "serial", "invoice_number", "issue_date", "seller", "items", "grand_total", "tax_method"),
        optional_fields=("buyer", "payment_method", "buyer_tax_code", "currency"),
        conditional_fields=("buyer_name", "buyer_address"),
        model_field_map=(
            ("template_code", ("metadata.form_number",)),
            ("serial", ("metadata.series",)),
            ("invoice_number", ("metadata.invoice_number",)),
            ("issue_date", ("issue_date",)),
            ("seller", ("issuer_name", "issuer_address", "issuer_tax_code")),
            ("items", ("items",)),
            ("grand_total", ("total_amount",)),
            ("tax_method", ("metadata.tax_regime",)),
            ("buyer", ("recipient_name", "recipient_address", "recipient_tax_code")),
            ("payment_method", ("metadata.payment_method",)),
            ("buyer_tax_code", ("recipient_tax_code",)),
            ("currency", ("currency",)),
        ),
    ),
    "adjustment_invoice": DocumentTypeSpec(
        type_key="adjustment_invoice",
        display_name="Hóa đơn Điều chỉnh",
        category="tax_invoice",
        description="Hóa đơn điều chỉnh tăng/giảm có tham chiếu hóa đơn gốc, delta có dấu và trạng thái sau điều chỉnh.",
        status="supported",
        in_mvp=True,
        legal_profile_id="ND254-2026-ARTICLE-10-TT91-2026-ARTICLE-10",
        legal_profile_status="process-profile-documented",
        required_fields=("reference_invoice", "adjustment_reason", "issue_date", "seller", "buyer", "items", "grand_total", "adjustment_direction", "source_invoice_type"),
        optional_fields=("note", "vat_amount", "adjustment_agreement_reference"),
        conditional_fields=("vat_breakdown",),
        model_field_map=(
            ("reference_invoice", ("metadata.references_document_id", "metadata.reference_series", "metadata.reference_invoice_number", "metadata.reference_issue_date")),
            ("adjustment_reason", ("metadata.reason",)),
            ("issue_date", ("issue_date",)),
            ("seller", ("issuer_name", "issuer_address", "issuer_tax_code")),
            ("buyer", ("recipient_name", "recipient_address", "recipient_tax_code")),
            ("items", ("items",)),
            ("grand_total", ("total_amount",)),
            ("adjustment_direction", ("metadata.adjustment_direction",)),
            ("source_invoice_type", ("metadata.root_invoice_type",)),
            ("note", ("metadata.note",)),
            ("vat_amount", ("metadata.vat_amount",)),
            ("vat_breakdown", ("metadata.vat_breakdown",)),
            ("adjustment_agreement_reference", ("metadata.adjustment_agreement_reference",)),
        ),
    ),
    "replacement_invoice": DocumentTypeSpec(
        type_key="replacement_invoice",
        display_name="Hóa đơn Thay thế",
        category="tax_invoice",
        description="Hóa đơn thay thế toàn bộ có tham chiếu hóa đơn gốc; giá trị hóa đơn thay thế độc lập, không cộng với hóa đơn cũ.",
        status="supported",
        in_mvp=True,
        legal_profile_id="ND254-2026-ARTICLE-10-TT91-2026-ARTICLE-10",
        legal_profile_status="process-profile-documented",
        required_fields=("reference_invoice", "replacement_reason", "issue_date", "seller", "buyer", "items", "grand_total", "source_invoice_type"),
        optional_fields=("note",),
        conditional_fields=("vat_breakdown",),
        model_field_map=(
            ("reference_invoice", ("metadata.references_document_id", "metadata.reference_series", "metadata.reference_invoice_number", "metadata.reference_issue_date")),
            ("replacement_reason", ("metadata.reason",)),
            ("issue_date", ("issue_date",)),
            ("seller", ("issuer_name", "issuer_address", "issuer_tax_code")),
            ("buyer", ("recipient_name", "recipient_address", "recipient_tax_code")),
            ("items", ("items",)),
            ("grand_total", ("total_amount",)),
            ("source_invoice_type", ("metadata.root_invoice_type",)),
            ("note", ("metadata.note",)),
            ("vat_breakdown", ("metadata.vat_breakdown",)),
        ),
    ),
    "state_budget_payment": DocumentTypeSpec(
        type_key="state_budget_payment",
        display_name="Giấy nộp tiền vào Ngân sách Nhà nước",
        category="tax_payment",
        description="Chứng từ nộp NSNN theo mẫu số 02, ký hiệu C1-02/NS; không phải hóa đơn bán hàng.",
        status="supported",
        in_mvp=True,
        legal_profile_id="ND347-2025-MODEL-02-C1-02-NS",
        legal_profile_status="official-form-profile-documented",
        required_fields=("form_code", "form_symbol", "taxpayer_name", "taxpayer_tax_code", "taxpayer_address", "payment_date", "authorized_payer_name", "treasury_name", "receiving_agency", "payment_method", "currency", "payment_lines", "treasury_account", "amount", "amount_in_words"),
        optional_fields=("beneficiary_account", "bank_name", "reference_code", "authorized_payer_address", "treasury_account"),
        conditional_fields=("decision_number", "payment_order_number"),
        model_field_map=(
            ("form_code", ("metadata.form_code",)),
            ("form_symbol", ("metadata.form_symbol",)),
            ("taxpayer_name", ("metadata.taxpayer_name",)),
            ("taxpayer_tax_code", ("metadata.taxpayer_tax_code",)),
            ("taxpayer_address", ("metadata.taxpayer_address",)),
            ("payment_date", ("metadata.payment_date",)),
            ("authorized_payer_name", ("metadata.authorized_payer_name",)),
            ("treasury_name", ("metadata.treasury_name",)),
            ("receiving_agency", ("metadata.receiving_agency",)),
            ("payment_method", ("metadata.payment_method",)),
            ("currency", ("currency",)),
            ("payment_lines", ("metadata.payment_lines",)),
            ("amount", ("total_amount",)),
            ("amount_in_words", ("metadata.amount_in_words",)),
            ("beneficiary_account", ("metadata.beneficiary_account",)),
            ("bank_name", ("metadata.bank_name",)),
            ("reference_code", ("reference_code",)),
            ("authorized_payer_address", ("metadata.authorized_payer_address",)),
            ("treasury_account", ("metadata.treasury_account",)),
            ("decision_number", ("metadata.decision_number",)),
            ("payment_order_number", ("metadata.payment_order_number",)),
        ),
    ),
    "tax_notice": DocumentTypeSpec(
        type_key="tax_notice",
        display_name="Thông báo nghĩa vụ thuế (01/NVT)",
        category="tax_administration",
        description="Thông báo nghĩa vụ thuế mẫu 01/NVT theo thông tin công bố áp dụng từ kỳ 11/2026; không đại diện mọi loại thông báo của cơ quan thuế.",
        status="supported",
        in_mvp=True,
        legal_profile_id="GDT-01-NVT-2026-11",
        legal_profile_status="current-notice-profile-documented",
        required_fields=("notice_code", "notice_number", "notice_date", "issuing_tax_authority", "taxpayer_name", "taxpayer_tax_code", "tax_obligations", "total_due", "deadline_date", "content"),
        optional_fields=("taxpayer_address", "contact", "reference_code"),
        conditional_fields=("overpaid_amount", "penalty_amount", "late_payment_amount"),
        model_field_map=(
            ("notice_code", ("metadata.notice_code",)),
            ("notice_number", ("metadata.notice_number",)),
            ("notice_date", ("issue_date",)),
            ("issuing_tax_authority", ("issuer_name",)),
            ("taxpayer_name", ("recipient_name",)),
            ("taxpayer_tax_code", ("recipient_tax_code",)),
            ("tax_obligations", ("metadata.tax_obligations",)),
            ("total_due", ("total_amount",)),
            ("deadline_date", ("metadata.deadline_date",)),
            ("content", ("metadata.content",)),
            ("taxpayer_address", ("recipient_address",)),
            ("contact", ("metadata.contact",)),
            ("reference_code", ("reference_code",)),
            ("overpaid_amount", ("metadata.overpaid_amount",)),
            ("penalty_amount", ("metadata.penalty_amount",)),
            ("late_payment_amount", ("metadata.late_payment_amount",)),
        ),
    ),
    "fee_receipt": DocumentTypeSpec(
        type_key="fee_receipt",
        display_name="Biên lai điện tử thu phí, lệ phí",
        category="receipt",
        description="Biên lai điện tử ký hiệu mẫu EBL02 (có mệnh giá), hiển thị theo mẫu tham khảo 01/PLPĐT.",
        status="supported",
        in_mvp=True,
        legal_profile_id="ND254-2026-ARTICLE-23-TT91-2026-APPENDIX-II-V",
        legal_profile_status="receipt-identifier-profile-documented",
        required_fields=("template_code", "display_form_code", "serial", "receipt_number", "issue_date", "collector_name", "collector_tax_code", "payer_name", "revenue_type", "amount", "amount_in_words"),
        optional_fields=("payer_address", "payer_tax_code", "payment_method", "collection_authority"),
        conditional_fields=("collection_reference",),
        model_field_map=(
            ("template_code", ("metadata.template_code",)),
            ("display_form_code", ("metadata.display_form_code",)),
            ("serial", ("metadata.serial",)),
            ("receipt_number", ("metadata.receipt_number",)),
            ("issue_date", ("issue_date",)),
            ("collector_name", ("issuer_name",)),
            ("collector_tax_code", ("issuer_tax_code",)),
            ("payer_name", ("recipient_name",)),
            ("revenue_type", ("metadata.revenue_type",)),
            ("amount", ("total_amount",)),
            ("amount_in_words", ("metadata.amount_in_words",)),
            ("payer_address", ("recipient_address",)),
            ("payer_tax_code", ("recipient_tax_code",)),
            ("payment_method", ("metadata.payment_method",)),
            ("collection_authority", ("metadata.collection_authority",)),
            ("collection_reference", ("metadata.collection_reference",)),
        ),
    ),
    "pit_withholding": DocumentTypeSpec(
        type_key="pit_withholding",
        display_name="Chứng từ khấu trừ thuế TNCN",
        category="withholding_certificate",
        description="Chứng từ khấu trừ thuế TNCN mẫu 03/TNCN; thông tin người nhận hỗ trợ mã số thuế hoặc số định danh cá nhân.",
        status="supported",
        in_mvp=True,
        legal_profile_id="ND254-2026-ARTICLE-23-TT91-2026-APPENDIX-II",
        legal_profile_status="certificate-identifier-profile-documented",
        required_fields=("template_code", "serial", "certificate_number", "issue_date", "withholding_org", "individual_name", "individual_address", "individual_phone", "income_type", "income_period", "taxable_income", "compulsory_insurance", "charitable_contributions", "withheld_tax"),
        optional_fields=("nationality", "payment_date"),
        conditional_fields=("individual_tax_code", "citizen_id"),
        model_field_map=(
            ("template_code", ("metadata.template_code",)),
            ("serial", ("metadata.serial",)),
            ("certificate_number", ("metadata.certificate_number",)),
            ("issue_date", ("issue_date",)),
            ("withholding_org", ("issuer_name", "issuer_address", "issuer_tax_code")),
            ("individual_name", ("recipient_name",)),
            ("individual_address", ("recipient_address",)),
            ("individual_phone", ("metadata.individual_phone",)),
            ("nationality", ("metadata.nationality",)),
            ("income_type", ("metadata.income_type",)),
            ("income_period", ("metadata.income_period",)),
            ("taxable_income", ("metadata.taxable_income",)),
            ("compulsory_insurance", ("metadata.compulsory_insurance",)),
            ("charitable_contributions", ("metadata.charitable_contributions",)),
            ("withheld_tax", ("metadata.withheld_tax",)),
            ("individual_tax_code", ("recipient_tax_code",)),
            ("citizen_id", ("metadata.citizen_id",)),
            ("payment_date", ("metadata.payment_date",)),
        ),
    ),
    "non_tax_document": DocumentTypeSpec(
        type_key="non_tax_document",
        display_name="Tài liệu không liên quan đến thuế",
        category="non_tax",
        description="Tài liệu đối chứng negative; chưa có generator được phê duyệt.",
        status="planned",
        in_mvp=False,
        model_kind="none",
        required_fields=("document_title", "content"),
        optional_fields=("issue_date", "amount"),
        legal_profile_id="not-applicable",
        legal_profile_status="not-applicable",
    ),
}


def get_document_type(type_key: str) -> DocumentTypeSpec:
    if type_key not in DOCUMENT_TYPE_REGISTRY:
        raise KeyError(f"Unsupported or unknown document type_key: '{type_key}'")
    return DOCUMENT_TYPE_REGISTRY[type_key]


def get_model_field_paths(type_key: str, schema_field: str) -> tuple[str, ...]:
    return get_document_type(type_key).model_paths_for(schema_field)
