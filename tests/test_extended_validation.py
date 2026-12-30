from decimal import Decimal
from types import SimpleNamespace

import pytest
import json
import hashlib
import xml.etree.ElementTree as ET
import pymupdf

from dataset_generator.extended_docs import create_extended_document
from dataset_generator.extended_validation import validate_extended_document
from dataset_generator.bundle_tools import add_xml_and_refresh_manifest
from dataset_generator.registry import DOCUMENT_TYPE_REGISTRY


def make_document(**overrides):
    values = {
        "document_id": "doc-001",
        "document_type": "sales_invoice",
        "title": "HÓA ĐƠN BÁN HÀNG",
        "issue_date": "2026-11-25",
        "reference_code": "2C26TAA-00000001",
        "issuer_name": "CÔNG TY BÁN HÀNG",
        "issuer_tax_code": "9901234567",
        "issuer_address": "Đà Nẵng",
        "recipient_name": "CÔNG TY MUA HÀNG",
        "recipient_tax_code": "9912345678",
        "recipient_address": "Hồ Chí Minh",
        "total_amount": Decimal("110"),
        "metadata": {},
        "items": [
            {
                "name": "Dịch vụ mẫu",
                "unit": "Gói",
                "quantity": Decimal("1"),
                "unit_price": Decimal("110"),
                "amount": Decimal("110"),
            }
        ],
    }
    values.update(overrides)
    document_type = values["document_type"]
    required_metadata = {
        "sales_invoice": {
            "form_number": "02/BH",
            "series": "2C26TAA",
            "invoice_number": "00000001",
            "tax_regime": "Trực tiếp trên doanh thu",
            "tax_method": "Trực tiếp trên doanh thu",
        },
        "adjustment_invoice": {
            "reference_series": "C26TAA",
            "reference_invoice_number": "00000001",
            "reference_issue_date": "2026-11-01",
            "references_document_id": "vat-original-001",
            "reason": "Điều chỉnh dữ liệu giả lập",
            "root_invoice_type": "vat_invoice",
            "adjustment_direction": "increase",
            "adjustment_delta_signed": Decimal("1"),
            "scenario_id": "scenario-001",
        },
        "replacement_invoice": {
            "reference_series": "C26TAA",
            "reference_invoice_number": "00000001",
            "reference_issue_date": "2026-11-01",
            "references_document_id": "vat-original-001",
            "reason": "Thay thế dữ liệu giả lập",
            "root_invoice_type": "vat_invoice",
            "replacement_mode": "replace_entire_original",
        },
        "fee_receipt": {
            "template_code": "EBL02",
            "display_form_code": "01/PLPĐT",
            "serial": "26TAA",
            "receipt_number": "00000001",
            "revenue_type": "Lệ phí mẫu",
            "amount_in_words": "Một trăm mười đồng",
        },
        "pit_withholding": {
            "template_code": "03/TNCN",
            "serial": "CT26AA",
            "certificate_number": "00000001",
            "taxable_income": Decimal("1000"),
            "compulsory_insurance": Decimal("0"),
            "charitable_contributions": Decimal("0"),
            "withheld_tax": Decimal("110"),
            "income_type": "Thu nhập từ tiền lương, tiền công",
            "income_period": "Tháng 10/2026",
            "individual_phone": "0900000000",
            "nationality": "Việt Nam",
            "payment_date": "2026-11-25",
            "citizen_id": "012345678901",
        },
    }.get(document_type, {})
    values["metadata"] = {
        **required_metadata,
        **(values.get("metadata") or {}),
    }
    return SimpleNamespace(**values)


def test_valid_extended_document_has_no_errors():
    assert validate_extended_document(make_document()) == []


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_non_finite_total_is_rejected(value):
    errors = validate_extended_document(make_document(total_amount=value))
    assert "total_amount must be a finite valid number" in errors


def test_invalid_calendar_date_is_rejected():
    errors = validate_extended_document(make_document(issue_date="2026-02-30"))
    assert "issue_date must use YYYY-MM-DD" in errors


def test_malformed_item_is_reported_without_crashing():
    errors = validate_extended_document(make_document(items=[None]))
    assert "items[0] must be an object" in errors


def test_non_finite_line_amount_is_rejected():
    item = {
        "name": "Dịch vụ mẫu",
        "unit": "Gói",
        "quantity": Decimal("1"),
        "unit_price": Decimal("110"),
        "amount": Decimal("NaN"),
    }
    errors = validate_extended_document(make_document(items=[item]))
    assert "items[0].amount must be a finite valid number" in errors


def test_vat_breakdown_must_match_lines_and_total():
    errors = validate_extended_document(
        make_document(
            document_type="adjustment_invoice",
            total_amount=Decimal("118"),
            metadata={
                "subtotal": Decimal("110"),
                "vat_amount": Decimal("8"),
            },
        )
    )
    assert errors == []


def test_vat_breakdown_rejects_inconsistent_total():
    errors = validate_extended_document(
        make_document(
            document_type="adjustment_invoice",
            total_amount=Decimal("119"),
            metadata={
                "subtotal": Decimal("110"),
                "vat_amount": Decimal("8"),
            },
        )
    )
    assert "subtotal + vat_amount does not match total_amount" in errors


def test_sales_adjustment_subtotal_without_vat_is_valid():
    errors = validate_extended_document(
        make_document(
            document_type="adjustment_invoice",
            total_amount=Decimal("110"),
            metadata={"subtotal": Decimal("110"), "tax_regime": "Trực tiếp trên doanh thu"},
        )
    )
    assert errors == []


def test_subtotal_without_vat_must_match_total():
    errors = validate_extended_document(
        make_document(
            document_type="adjustment_invoice",
            total_amount=Decimal("111"),
            metadata={"subtotal": Decimal("110")},
        )
    )
    assert "subtotal does not match total_amount" in errors


@pytest.mark.parametrize("doc_type", [
    "sales_invoice",
    "adjustment_invoice",
    "replacement_invoice",
    "state_budget_payment",
    "tax_notice",
    "fee_receipt",
    "pit_withholding",
])
def test_extended_generators_meet_their_mapped_structural_contract(doc_type):
    document = create_extended_document(doc_type, seed=20261230)
    assert validate_extended_document(document) == []


def test_fee_receipt_rejects_invalid_template_serial_and_number():
    document = create_extended_document("fee_receipt", seed=20261230)
    document.metadata["template_code"] = "01BLP"
    document.metadata["serial"] = "BL26P"
    document.metadata["receipt_number"] = "123456789"
    errors = validate_extended_document(document)
    assert "fee_receipt template_code must be EBL01 or EBL02" in errors
    assert "fee_receipt serial must use YYTAA format" in errors
    assert "receipt_number must contain 1 to 8 digits" in errors


def test_pit_withholding_requires_circular_91_identifier_and_amounts():
    document = create_extended_document("pit_withholding", seed=20261230)
    assert document.metadata["template_code"] == "03/TNCN"
    assert document.metadata["serial"] == "CT26AA"
    assert len(document.metadata["certificate_number"]) == 8
    document.metadata["serial"] = "CT26T"
    document.metadata["withheld_tax"] = Decimal("40000000")
    errors = validate_extended_document(document)
    assert "PIT withholding serial must use CTYYAA format" in errors
    assert "withheld_tax cannot exceed taxable_income" in errors


@pytest.mark.parametrize("doc_type", [
    "sales_invoice",
    "adjustment_invoice",
    "replacement_invoice",
    "state_budget_payment",
    "tax_notice",
    "fee_receipt",
    "pit_withholding",
])
def test_core_bundle_pdf_xml_ground_truth_and_manifest_are_consistent(doc_type, tmp_path):
    document = create_extended_document(doc_type, seed=20261230)
    assert validate_extended_document(document) == []

    out_dir = tmp_path / document.document_id
    from dataset_generator.extended_docs import write_extended_bundle
    write_extended_bundle(document, out_dir, seed=20261230)
    xml_path = add_xml_and_refresh_manifest(out_dir, f"{doc_type}.xml")

    with pymupdf.open(out_dir / "document.pdf") as pdf:
        pdf_text = "\n".join(page.get_text() for page in pdf)
    assert "DỮ LIỆU GIẢ LẬP - KHÔNG CÓ GIÁ TRỊ PHÁP LÝ" in pdf_text
    assert "CHỮ KÝ SỐ / MÃ XÁC THỰC: KHÔNG ĐƯỢC TẠO" in pdf_text

    xml_root = ET.parse(xml_path).getroot()
    assert xml_root.tag == "SyntheticTaxDocument"
    assert xml_root.attrib["schemaStatus"] == "unverified"
    assert xml_root.findtext("DocumentType") == doc_type

    ground_truth = json.loads((out_dir / "ground_truth.json").read_text(encoding="utf-8"))
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    spec = DOCUMENT_TYPE_REGISTRY[doc_type]
    assert ground_truth["document_label"] == "core_synthetic"
    assert ground_truth["generator_status"] == "supported"
    assert ground_truth["in_mvp"] is True
    assert ground_truth["schema_verified"] is False
    assert ground_truth["digital_signature_created"] is False
    for field_name in spec.required_fields:
        assert field_name in ground_truth["fields"]
        assert ground_truth["fields"][field_name]["present"] is True

    assert manifest["generator_status"] == "supported"
    assert manifest["validation_status"] == "core_synthetic_passed"
    assert manifest["xml_schema_verified"] is False
    assert manifest["digital_signature_created"] is False
    xml_record = manifest["artifacts"][xml_path.name]
    assert xml_record["sha256"] == hashlib.sha256(xml_path.read_bytes()).hexdigest()


def test_state_budget_payment_rejects_payment_line_total_mismatch():
    document = create_extended_document("state_budget_payment", seed=20261230)
    document.metadata["payment_lines"][0]["amount"] += Decimal("1")
    errors = validate_extended_document(document)
    assert "payment_lines total does not match total_amount" in errors


def test_tax_notice_rejects_obligation_total_mismatch():
    document = create_extended_document("tax_notice", seed=20261230)
    document.metadata["tax_obligations"][0]["amount"] += Decimal("1")
    errors = validate_extended_document(document)
    assert "tax_obligations total does not match total_due" in errors


def test_adjustment_invoice_requires_real_source_reference_fields():
    document = create_extended_document("adjustment_invoice", seed=20261230)
    document.metadata.pop("references_document_id")
    document.metadata["adjustment_direction"] = "increase"
    document.metadata["adjustment_delta_signed"] = Decimal("0")
    errors = validate_extended_document(document)
    assert any("references_document_id" in error for error in errors)
    assert "increase adjustment must have a positive signed delta" in errors


def test_sales_invoice_requires_direct_tax_method():
    document = create_extended_document("sales_invoice", seed=20261230)
    document.metadata["tax_method"] = "Khấu trừ"
    errors = validate_extended_document(document)
    assert "sales_invoice tax_method must be direct method" in errors


def test_pit_withholding_requires_recipient_tax_or_citizen_identifier():
    document = create_extended_document("pit_withholding", seed=20261230)
    document.recipient_tax_code = ""
    document.metadata.pop("citizen_id")
    errors = validate_extended_document(document)
    assert "individual_tax_code or citizen_id is required" in errors
