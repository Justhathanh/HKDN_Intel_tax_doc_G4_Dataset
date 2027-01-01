
from __future__ import annotations

import json
import re
import secrets
import shutil
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from decimal import Decimal, InvalidOperation
from .exporters import export_pdf, write_bundle, write_corrupted_bundle
from .extended_docs import ExtendedDocument, create_extended_document, render_extended_pdf, write_extended_bundle
from .factory import create_sample_invoice, mutate_invoice, BUYERS, SELLERS
from .model import CanonicalInvoice, InvoiceLine, Party
from .registry import DOCUMENT_TYPE_REGISTRY
from .validation import validate_invoice
from .extended_validation import validate_extended_document
from .bundle_tools import add_xml_and_refresh_manifest, add_adjustment_scenario_xml, build_dataset_index, create_upload_archive
from .quality_pipeline import (
    add_page_assets,
    build_duplicate_sample,
    build_mixed_sample,
    expand_invoice_for_multi_page,
    finalize_dataset_quality,
)


ROOT = Path(__file__).resolve().parents[3]
OUTPUT_ROOT = ROOT / "datasets" / "companies"

# Chỉ các loại này có cấu trúc bên phát hành/bên nhận tương ứng
# với quan hệ người bán/người mua của hóa đơn.
INVOICE_LIKE_TYPES = {
    "vat_invoice",
    "sales_invoice",
    "adjustment_invoice",
    "replacement_invoice",
}

# Các loại này đã có hàm sinh trong extended_docs.py.
EXTENDED_GENERATOR_TYPES = {
    "sales_invoice",
    "adjustment_invoice",
    "replacement_invoice",
    "state_budget_payment",
    "tax_notice",
    "fee_receipt",
    "pit_withholding",
}


def _apply_company_to_vat(invoice: Any, company: dict, direction: str) -> None:
    party = Party(
        name=company["legal_name"],
        address=company.get("address", ""),
        tax_code=company["tax_code"],
    )

    if direction == "incoming":
        invoice.buyer = party
    else:
        invoice.seller = party
    if invoice.buyer.tax_code == invoice.seller.tax_code:
        pool = SELLERS if direction == "incoming" else BUYERS
        name, address, tax_code, *_ = next(item for item in pool if item[2] != company["tax_code"])
        if direction == "incoming":
            invoice.seller = Party(name, address, tax_code)
        else:
            invoice.buyer = Party(name, address, tax_code)

    invoice.extra["pilot_company"] = {
        "company_id": company["id"],
        "display_name": company.get("name", company["legal_name"]),
        "industry": company.get("industry", ""),
        "invoice_direction": direction,
    }


def _apply_company_to_extended(doc: Any, company: dict, direction: str) -> None:
    """
    Gắn doanh nghiệp thử nghiệm vào đúng vai trò nghiệp vụ
    của từng loại chứng từ.
    """
    doc.metadata["pilot_company"] = {
        "company_id": company["id"],
        "display_name": company.get("name", company["legal_name"]),
        "industry": company.get("industry", ""),
        "selected_direction": direction,
    }

    company_fields = {
        "name": company["legal_name"],
        "tax_code": company["tax_code"],
        "address": company.get("address", ""),
    }

    # Chứng từ có quan hệ người bán - người mua.
    if doc.document_type in INVOICE_LIKE_TYPES:
        role = "recipient" if direction == "incoming" else "issuer"

    # Chứng từ ngân sách: doanh nghiệp là người nộp tiền.
    elif doc.document_type == "state_budget_payment":
        role = "recipient"

    # Thông báo thuế: doanh nghiệp là người nhận thông báo.
    elif doc.document_type == "tax_notice":
        role = "recipient"

    # Biên lai phí, lệ phí: doanh nghiệp là người nộp phí.
    elif doc.document_type == "fee_receipt":
        role = "recipient"

    # Chứng từ khấu trừ PIT: doanh nghiệp là đơn vị khấu trừ.
    elif doc.document_type == "pit_withholding":
        role = "issuer"

    else:
        return

    setattr(doc, f"{role}_name", company_fields["name"])
    setattr(doc, f"{role}_tax_code", company_fields["tax_code"])
    setattr(doc, f"{role}_address", company_fields["address"])

    if doc.document_type in INVOICE_LIKE_TYPES and doc.issuer_tax_code == doc.recipient_tax_code:
        opposite = "issuer" if role == "recipient" else "recipient"
        pool = SELLERS if opposite == "issuer" else BUYERS
        name, address, tax_code, *_ = next(item for item in pool if item[2] != company["tax_code"])
        for field, value in (("name", name), ("address", address), ("tax_code", tax_code)):
            setattr(doc, f"{opposite}_{field}", value)

    # Keep duplicated business fields synchronized with the party chosen for the batch.
    if doc.document_type == "state_budget_payment":
        doc.metadata.update({
            "taxpayer_name": company_fields["name"],
            "taxpayer_tax_code": company_fields["tax_code"],
            "taxpayer_address": company_fields["address"],
            "authorized_payer_name": company_fields["name"],
            "authorized_payer_address": company_fields["address"],
        })


def _short_document_base(document_type: str, code: str | int, role: str | None = None) -> str:
    prefixes = {
        "vat_invoice": "tax_invoice",
        "sales_invoice": "sales_invoice",
        "adjustment_invoice": "adjustment_invoice",
        "replacement_invoice": "replacement_invoice",
        "state_budget_payment": "state_budget_payment",
        "tax_notice": "tax_notice",
        "fee_receipt": "fee_receipt",
        "pit_withholding": "pit_withholding",
    }
    prefix = prefixes.get(document_type, document_type)
    formatted_code = f"{int(code):03d}"
    # Scenario labels belong in metadata, never in the canonical folder/file stem.
    return f"{prefix}{formatted_code}"

    
def _allocate_document_dir(
    documents_dir: Path,
    document_type: str,
    code: str | int,
    role: str | None = None,
) -> Path:
    """Allocate a unique type-prefixed folder with exactly one three-digit code."""
    documents_dir.mkdir(parents=True, exist_ok=True)
    prefix = _short_document_base(document_type, 1).removesuffix("001")
    selected_code = int(code)
    for _ in range(999):
        if not 1 <= selected_code <= 999:
            selected_code = secrets.randbelow(999) + 1
        base_without_role = f"{prefix}{selected_code:03d}"
        collision = any(
            existing.is_dir()
            and (
                existing.name == base_without_role
                or existing.name.startswith(f"{base_without_role}_")
            )
            for existing in documents_dir.iterdir()
        )
        if not collision:
            base_name = _short_document_base(document_type, selected_code, role)
            path = documents_dir / base_name
            path.mkdir(parents=True, exist_ok=False)
            return path
        selected_code = secrets.randbelow(999) + 1
    raise ValueError(f"No free three-digit filename code remains for {document_type}")


def _folder_filename_code(document_dir: Path) -> str:
    match = re.search(r"(\d{3})(?:_[a-z][a-z0-9_-]*)?$", document_dir.name)
    if not match:
        raise ValueError(f"Document folder does not follow the three-digit naming contract: {document_dir.name}")
    return match.group(1)


def _record_folder_metadata(document_dir: Path, filename_code: int) -> None:
    manifest_path = document_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["filename_code"] = _folder_filename_code(document_dir)
    manifest["folder_name"] = document_dir.name
    manifest["relative_path"] = document_dir.relative_to(document_dir.parents[1]).as_posix()
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _rename_pdf_artifacts(document_dir: Path, base_name: str, primary_pdf: str) -> None:
    source = document_dir / primary_pdf
    target = document_dir / f"{base_name}.pdf"
    if source.exists() and source != target:
        source.rename(target)
    scan = document_dir / "invoice_scan.pdf"
    scan_target = document_dir / f"{base_name}_scan.pdf"
    if scan.exists() and scan != scan_target:
        scan.rename(scan_target)

    images_dir = document_dir / "images"
    if images_dir.is_dir():
        for image_path in list(images_dir.iterdir()):
            if image_path.is_file() and image_path.name.startswith("page-001"):
                image_target = images_dir / f"{base_name}_{image_path.name}"
                if image_path != image_target:
                    image_path.rename(image_target)


def _build_adjusted_invoice_snapshot(original: CanonicalInvoice, adjustment: Any) -> CanonicalInvoice:
    """Build the complete invoice state after applying an adjustment delta."""
    metadata = adjustment.metadata
    subtotal_delta = Decimal(str(metadata["subtotal"]))
    signed_subtotal_delta = (
        -subtotal_delta
        if metadata["adjustment_direction"] == "decrease"
        else subtotal_delta
    )
    adjustment_line = InvoiceLine(
        name=f"Điều chỉnh {metadata['adjustment_direction']} theo {adjustment.reference_code}",
        unit="Khoản",
        quantity=Decimal("1"),
        unit_price=signed_subtotal_delta,
        vat_rate=Decimal("8"),
    )
    extra = dict(original.extra)
    extra["scenario"] = {
        "scenario_id": metadata["scenario_id"],
        "role": "adjusted",
        "root_document_id": original.document_id,
        "adjustment_document_id": adjustment.document_id,
        "adjustment_reason": metadata["reason"],
        "adjustment_direction": metadata["adjustment_direction"],
        "adjustment_delta_signed": str(metadata["adjustment_delta_signed"]),
        "expected_final_total": str(metadata["scenario_expected"]["final_total"]),
    }
    return CanonicalInvoice(
        document_id=f"{original.document_id}-adjusted",
        document_type="vat_invoice",
        issue_date=adjustment.issue_date,
        form_number=original.form_number,
        series=original.series,
        invoice_number=original.invoice_number,
        seller=original.seller,
        buyer=original.buyer,
        lines=[*original.lines, adjustment_line],
        currency=original.currency,
        payment_method=original.payment_method,
        synthetic=True,
        legal_profile_version=original.legal_profile_version,
        xml_schema_version=original.xml_schema_version,
        thtax_core_contract_version=original.thtax_core_contract_version,
        extra=extra,
    )


def _build_adjusted_sales_snapshot(original: ExtendedDocument, adjustment: Any) -> ExtendedDocument:
    """Build the post-adjustment state for a non-VAT sales invoice."""
    metadata = adjustment.metadata
    signed_delta = Decimal(str(metadata["adjustment_delta_signed"]))
    snapshot_metadata = dict(original.metadata)
    snapshot_metadata["scenario"] = {
        "scenario_id": metadata["scenario_id"],
        "role": "adjusted",
        "root_document_id": original.document_id,
        "adjustment_document_id": adjustment.document_id,
        "root_invoice_type": "sales_invoice",
        "adjustment_direction": metadata["adjustment_direction"],
        "adjustment_delta_signed": str(signed_delta),
        "expected_final_total": str(metadata["scenario_expected"]["final_total"]),
    }
    snapshot_metadata["scenario_expected"] = metadata["scenario_expected"]
    return ExtendedDocument(
        document_id=f"{original.document_id}-adjusted",
        document_type="sales_invoice",
        title="HÓA ĐƠN BÁN HÀNG SAU ĐIỀU CHỈNH",
        issue_date=adjustment.issue_date,
        reference_code=original.reference_code,
        issuer_name=original.issuer_name,
        issuer_tax_code=original.issuer_tax_code,
        issuer_address=original.issuer_address,
        recipient_name=original.recipient_name,
        recipient_tax_code=original.recipient_tax_code,
        recipient_address=original.recipient_address,
        total_amount=Decimal(str(metadata["scenario_expected"]["final_total"])),
        currency=original.currency,
        schema_verified=False,
        synthetic=True,
        metadata=snapshot_metadata,
        items=[
            *original.items,
            {
                "name": f"Điều chỉnh {metadata['adjustment_direction']} theo {adjustment.reference_code}",
                "unit": "Khoản",
                "quantity": Decimal("1"),
                "unit_price": signed_delta,
                "amount": signed_delta,
            },
        ],
    )


def create_batch(
    company: dict,
    document_types: list[str],
    direction: str,
    count_per_type: int,
    seed: int,
    include_negative: bool,
    allow_unverified: bool = False,
    adjustment_original_type: str = "vat_invoice",
    counts_by_type: dict[str, int] | None = None,
) -> Path:
    if adjustment_original_type not in {"vat_invoice", "sales_invoice"}:
        raise ValueError("adjustment_original_type must be vat_invoice or sales_invoice")
    if not document_types:
        raise ValueError("Select at least one document type")
    if count_per_type < 1:
        raise ValueError("count_per_type must be >= 1")
    effective_counts = {
        type_key: int(counts_by_type[type_key])
        if counts_by_type is not None and type_key in counts_by_type
        else int(count_per_type)
        for type_key in document_types
    }
    if counts_by_type is not None and set(counts_by_type) != set(document_types):
        raise ValueError("counts_by_type must contain exactly the selected document types")
    invalid_counts = {key: value for key, value in effective_counts.items() if value < 1}
    if invalid_counts:
        raise ValueError(f"Each selected document type must request at least 1 sample: {invalid_counts}")
    if direction not in {"incoming", "outgoing"}:
        raise ValueError("direction must be incoming or outgoing")

    unknown = set(document_types) - set(DOCUMENT_TYPE_REGISTRY)
    if unknown:
        raise ValueError(f"Unknown document types: {', '.join(sorted(unknown))}")

    for type_key in document_types:
        spec = DOCUMENT_TYPE_REGISTRY[type_key]

        if type_key == "non_tax_document":
            raise ValueError(
                "non_tax_document is planned and does not have an approved generator"
            )
        if type_key not in EXTENDED_GENERATOR_TYPES and type_key != "vat_invoice":
            raise ValueError(f"No generator registered for {type_key}")
        if spec.status != "supported" and not allow_unverified:
            raise ValueError(
                f"{type_key} has status '{spec.status}'. "
                "Enable allow_unverified to generate reference samples."
            )

    timestamp = datetime.now().astimezone()
    batch_id = f"BATCH-{timestamp:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    batch_dir = OUTPUT_ROOT / company["id"] / batch_id
    documents_dir = batch_dir / "documents"
    documents_dir.mkdir(parents=True, exist_ok=False)

    document_records: list[dict[str, Any]] = []
    validation_records: list[dict[str, Any]] = []

    # Initialize all requested document types before generation.
    # This prevents scenario originals from being reset when their
    # document type is processed later in document_types.
    valid_count_by_type: dict[str, int] = {
        type_key: 0 for type_key in document_types
    }

    negative_count = 0

    for type_index, type_key in enumerate(document_types):
        spec = DOCUMENT_TYPE_REGISTRY[type_key]

        for index in range(effective_counts[type_key]):
            current_seed = seed + type_index * 100_000 + index
            # Human-friendly lookup code only; collisions across files/batches are allowed.
            filename_code = secrets.randbelow(999) + 1

            if type_key == "vat_invoice":
                invoice = create_sample_invoice(current_seed, scenario="valid")
                _apply_company_to_vat(invoice, company, direction)
                if index == 0:
                    # One requested invoice becomes the explicit multi-page fixture;
                    # its document ID and folder remain unchanged.
                    expand_invoice_for_multi_page(invoice, seed=current_seed)

                seen = {
                    (record["series"], record["invoice_number"])
                    for record in document_records
                    if record.get("document_type") == "vat_invoice"
                    and record.get("series")
                    and record.get("invoice_number")
                }
                errors = validate_invoice(invoice, seen_references=seen)
                if errors:
                    raise ValueError(
                        f"VAT validation failed for {invoice.document_id}: "
                        + "; ".join(errors)
                    )

                output_dir = _allocate_document_dir(documents_dir, type_key, filename_code)
                write_bundle(invoice, output_dir)
                short_base = output_dir.name
                _rename_pdf_artifacts(output_dir, short_base, "invoice.pdf")
                add_xml_and_refresh_manifest(output_dir, f"{short_base}.xml")
                if index == 0:
                    add_page_assets(output_dir, short_base, invoice.to_dict())
                _record_folder_metadata(output_dir, filename_code)

                record = {
                    "document_id": invoice.document_id,
                    "document_type": type_key,
                    "document_label": "core_synthetic",
                    "validation_status": "passed",
                    "series": invoice.series,
                    "invoice_number": invoice.invoice_number,
                    "filename_code": _folder_filename_code(output_dir),
                    "folder_name": output_dir.name,
                    "relative_path": output_dir.relative_to(batch_dir).as_posix(),
                }

            else:
                scenario_original_record = None
                scenario_id = None
                adjusted_invoice_snapshot = None
                doc = create_extended_document(type_key, seed=current_seed)
                _apply_company_to_extended(doc, company, direction)

                if type_key in {"adjustment_invoice", "replacement_invoice"}:
                    scenario_id = str(uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"thtax-scenario-{type_key}-{current_seed}",
                    ))
                    original_type = (
                        adjustment_original_type
                        if type_key == "adjustment_invoice"
                        else "vat_invoice"
                    )
                    original_seed = current_seed + 50_000_000
                    if original_type == "vat_invoice":
                        original = create_sample_invoice(original_seed, scenario="valid")
                        _apply_company_to_vat(original, company, direction)
                        original_seller = original.seller
                        original_buyer = original.buyer
                        original_total = original.grand_total
                        original_series = original.series
                        original_invoice_number = original.invoice_number
                        original.extra["scenario"] = {
                            "scenario_id": scenario_id,
                            "role": "original",
                            "related_document_type": type_key,
                        }
                    else:
                        original = create_extended_document("sales_invoice", seed=original_seed)
                        _apply_company_to_extended(original, company, direction)
                        original_seller = type("PartyView", (), {
                            "name": original.issuer_name,
                            "tax_code": original.issuer_tax_code,
                            "address": original.issuer_address,
                        })()
                        original_buyer = type("PartyView", (), {
                            "name": original.recipient_name,
                            "tax_code": original.recipient_tax_code,
                            "address": original.recipient_address,
                        })()
                        original_total = original.total_amount
                        original_series = original.metadata.get("series", "")
                        original_invoice_number = original.metadata.get("invoice_number", "")
                        original.metadata.update({
                            "scenario_id": scenario_id,
                            "role": "original",
                            "related_document_id": doc.document_id,
                            "root_invoice_type": original_type,
                            "scenario": {
                                "scenario_id": scenario_id,
                                "role": "original",
                                "related_document_type": type_key,
                            },
                        })

                    # A dependent invoice cannot predate the invoice it references.
                    source_issue_date = date.fromisoformat(original.issue_date)
                    dependent_issue_date = date.fromisoformat(doc.issue_date)
                    if dependent_issue_date <= source_issue_date:
                        doc.issue_date = (source_issue_date + timedelta(days=1)).isoformat()

                    # Preserve identical seller/buyer parties across the linked documents.
                    doc.issuer_name = original_seller.name
                    doc.issuer_tax_code = original_seller.tax_code
                    doc.issuer_address = original_seller.address
                    doc.recipient_name = original_buyer.name
                    doc.recipient_tax_code = original_buyer.tax_code
                    doc.recipient_address = original_buyer.address
                    doc.metadata["root_invoice_type"] = original_type
                    doc.title = (
                        "HÓA ĐƠN BÁN HÀNG ĐIỀU CHỈNH"
                        if original_type == "sales_invoice" and type_key == "adjustment_invoice"
                        else doc.title
                    )
                    doc.metadata["reason"] = (
                        f"Điều chỉnh giá trị hóa đơn gốc {original_series}-{original_invoice_number}"
                        if type_key == "adjustment_invoice"
                        else f"Thay thế hóa đơn gốc {original_series}-{original_invoice_number}"
                    )
                    doc.metadata.update({
                        "scenario_id": scenario_id,
                        "role": "adjustment" if type_key == "adjustment_invoice" else "replacement",
                        "references_document_id": original.document_id,
                        "reference_invoice_number": original_invoice_number,
                        "reference_series": original_series,
                        "reference_issue_date": original.issue_date,
                    })

                    if type_key == "adjustment_invoice":
                        adjustment_subtotal = (original_total * Decimal("0.05")).quantize(Decimal("1"))
                        vat_amount = (
                            (adjustment_subtotal * Decimal("0.08")).quantize(Decimal("1"))
                            if original_type == "vat_invoice"
                            else Decimal("0")
                        )
                        doc.items = [{
                            "name": "Khoản điều chỉnh giá trị hàng hóa/dịch vụ (mẫu giả lập)",
                            "unit": "Khoản",
                            "quantity": Decimal("1"),
                            "unit_price": adjustment_subtotal,
                            "amount": adjustment_subtotal,
                        }]
                        doc.metadata["subtotal"] = adjustment_subtotal
                        if original_type == "vat_invoice":
                            doc.metadata["vat_amount"] = vat_amount
                        else:
                            doc.metadata.pop("vat_amount", None)
                            doc.metadata["tax_regime"] = "Trực tiếp trên doanh thu"
                        adjustment_direction = "decrease" if current_seed % 2 == 0 else "increase"
                        signed_delta = adjustment_subtotal + vat_amount
                        if adjustment_direction == "decrease":
                            signed_delta = -signed_delta
                        doc.metadata["adjustment_direction"] = adjustment_direction
                        doc.metadata["adjustment_delta_signed"] = signed_delta
                        doc.total_amount = adjustment_subtotal + vat_amount
                        doc.metadata["scenario_expected"] = {
                            "original_total": original_total,
                            "adjustment_delta": signed_delta,
                            "final_total": original_total + signed_delta,
                            "rule": "original_total_plus_signed_adjustment",
                        }
                        if original_type == "vat_invoice":
                            adjusted_invoice_snapshot = _build_adjusted_invoice_snapshot(original, doc)
                        else:
                            adjusted_invoice_snapshot = _build_adjusted_sales_snapshot(original, doc)
                    else:
                        doc.metadata["scenario_expected"] = {
                            "original_total": original_total,
                            "replacement_total": doc.total_amount,
                            "final_total": doc.total_amount,
                            "rule": "replacement_supersedes_original_not_additive",
                        }

                    if original_type == "vat_invoice":
                        original_errors = validate_invoice(original)
                        if original_errors:
                            raise ValueError(
                                f"Scenario original validation failed for {original.document_id}: "
                                + "; ".join(original_errors)
                            )
                        original_dir = _allocate_document_dir(documents_dir, original_type, filename_code)
                        write_bundle(original, original_dir)
                        root_base = original_dir.name
                        _rename_pdf_artifacts(original_dir, root_base, "invoice.pdf")
                    else:
                        original_errors = validate_extended_document(original)
                        if original_errors:
                            raise ValueError(
                                f"Scenario original validation failed for {original.document_id}: "
                                + "; ".join(original_errors)
                            )
                        original_dir = _allocate_document_dir(documents_dir, original_type, filename_code)
                        write_extended_bundle(original, original_dir, seed=original_seed)
                        root_base = original_dir.name
                        _rename_pdf_artifacts(original_dir, root_base, "document.pdf")
                    add_xml_and_refresh_manifest(original_dir, f"{root_base}.xml")
                    _record_folder_metadata(original_dir, filename_code)
                    scenario_original_record = {
                        "document_id": original.document_id,
                        "document_type": original_type,
                        "document_label": "core_synthetic",
                        "validation_status": "passed",
                        "scenario_id": scenario_id,
                        "scenario_role": "original",
                        "related_document_id": doc.document_id,
                        "series": original_series,
                        "invoice_number": original_invoice_number,
                        "filename_code": _folder_filename_code(original_dir),
                        "folder_name": original_dir.name,
                        "relative_path": original_dir.relative_to(batch_dir).as_posix(),
                    }

                errors = validate_extended_document(doc)
                if errors:
                    raise ValueError(
                        f"Extended validation failed for {doc.document_id}: "
                        + "; ".join(errors)
                    )

                output_dir = _allocate_document_dir(documents_dir, type_key, filename_code)
                write_extended_bundle(doc, output_dir, seed=current_seed)
                if scenario_id:
                    scenario_base = output_dir.name
                    if type_key == "adjustment_invoice":
                        _rename_pdf_artifacts(output_dir, scenario_base, "document.pdf")
                        if isinstance(adjusted_invoice_snapshot, CanonicalInvoice):
                            adjusted_snapshot_dict = adjusted_invoice_snapshot.to_dict()
                        else:
                            adjusted_snapshot_dict = adjusted_invoice_snapshot.to_dict()
                    else:
                        _rename_pdf_artifacts(output_dir, scenario_base, "document.pdf")
                        adjusted_snapshot_dict = None

                    if adjusted_snapshot_dict is not None:
                        (output_dir / "adjusted_state.json").write_text(
                            json.dumps(adjusted_snapshot_dict, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                        adjusted_pdf_path = output_dir / "adjusted_state.pdf"
                        if isinstance(adjusted_invoice_snapshot, ExtendedDocument):
                            render_extended_pdf(
                                adjusted_invoice_snapshot,
                                adjusted_pdf_path,
                            )
                        else:
                            export_pdf(
                                adjusted_invoice_snapshot,
                                adjusted_pdf_path,
                            )
                    add_adjustment_scenario_xml(
                        batch_dir,
                        original.document_id,
                        doc.document_id,
                        scenario_id,
                        f"{scenario_base}.xml",
                        type_key,
                        adjusted_snapshot=adjusted_snapshot_dict,
                    )
                else:
                    short_base = output_dir.name
                    _rename_pdf_artifacts(output_dir, short_base, "document.pdf")
                    add_xml_and_refresh_manifest(output_dir, f"{short_base}.xml")
                _record_folder_metadata(output_dir, filename_code)

                record = {
                    "document_id": doc.document_id,
                    "document_type": type_key,
                    "document_label": "core_synthetic",
                    "validation_status": "passed",
                    **({
                        "scenario_id": doc.metadata["scenario_id"],
                        "scenario_role": doc.metadata["role"],
                        "related_document_id": doc.metadata["references_document_id"],
                    } if type_key in {"adjustment_invoice", "replacement_invoice"} else {}),
                    "filename_code": _folder_filename_code(output_dir),
                    "folder_name": output_dir.name,
                    "relative_path": output_dir.relative_to(batch_dir).as_posix(),
                }

                if scenario_original_record:
                    document_records.append(scenario_original_record)
                    validation_records.append({
                        "document_id": scenario_original_record["document_id"],
                        "document_type": scenario_original_record["document_type"],
                        "status": scenario_original_record["validation_status"],
                        "errors": [],
                        "scenario_id": scenario_original_record["scenario_id"],
                        "scenario_role": "original",
                    })
                    original_type = scenario_original_record["document_type"]
                    valid_count_by_type[original_type] = valid_count_by_type.get(original_type, 0) + 1

            document_records.append(record)
            validation_records.append({
                "document_id": record["document_id"],
                "document_type": type_key,
                "status": record["validation_status"],
                "errors": [],
            })
            valid_count_by_type[type_key] += 1

    # Negative samples hiện chỉ hỗ trợ VAT Invoice.
    negative_by_type: dict[str, int] = {}
    if include_negative and "vat_invoice" in document_types:
        vat_negative_cases = [
            "missing_buyer_name",
            "invalid_tax_code",
            "negative_qty",
            "duplicate_reference",
        ]
        vat_dir = documents_dir / "negative"
        vat_dir.mkdir(parents=True, exist_ok=True)

        for index, case in enumerate(vat_negative_cases):
            bad_seed = seed + 900_000 + index
            invoice = create_sample_invoice(bad_seed, scenario="valid")
            _apply_company_to_vat(invoice, company, direction)
            invoice = mutate_invoice(
                invoice,
                seed=bad_seed,
                error_kind=case,
            )

            if case == "duplicate_reference":
                existing = next(
                    (
                        item for item in document_records
                        if item.get("document_type") == "vat_invoice"
                    ),
                    None,
                )
                if existing:
                    invoice.series = existing["series"]
                    invoice.invoice_number = existing["invoice_number"]

            seen_negative_refs = {
                (item["series"], item["invoice_number"])
                for item in document_records
                if item.get("document_type") == "vat_invoice"
                and item.get("series")
                and item.get("invoice_number")
            }
            errors = validate_invoice(invoice, seen_references=seen_negative_refs)
            negative_code = secrets.randbelow(999) + 1
            negative_dir = _allocate_document_dir(documents_dir, "vat_invoice", negative_code, case)
            write_bundle(
                invoice,
                negative_dir,
                validation_errors=errors,
            )
            negative_base = negative_dir.name
            _rename_pdf_artifacts(negative_dir, negative_base, "invoice.pdf")
            add_xml_and_refresh_manifest(negative_dir, f"{negative_base}.xml")
            _record_folder_metadata(negative_dir, negative_code)
            validation_records.append({
                "document_id": invoice.document_id,
                "document_type": "vat_invoice",
                "status": "negative_sample",
                "case": case,
                "errors": errors,
            })
            negative_by_type[case] = 1
            negative_count += 1

        for case in ("empty_pdf", "fake_pdf_text", "malformed_xml"):
            write_corrupted_bundle(
                vat_dir / f"corrupted-{case}",
                case_name=case,
            )
            validation_records.append({
                "document_id": f"corrupted-{case}",
                "document_type": "vat_invoice",
                "status": "corrupted_sample",
                "case": case,
                "errors": [case],
            })
            negative_count += 1

    status_by_type = {
        key: DOCUMENT_TYPE_REGISTRY[key].status
        for key in document_types
    }
    if "replacement_invoice" in document_types or (
        "adjustment_invoice" in document_types and adjustment_original_type == "vat_invoice"
    ):
        status_by_type["vat_invoice"] = DOCUMENT_TYPE_REGISTRY["vat_invoice"].status
    if "adjustment_invoice" in document_types and adjustment_original_type == "sales_invoice":
        status_by_type["sales_invoice"] = DOCUMENT_TYPE_REGISTRY["sales_invoice"].status

    manifest = {
        "batch_id": batch_id,
        "company": {
            key: company.get(key)
            for key in ("id", "name", "legal_name", "tax_code", "industry")
        },
        "document_types": document_types,
        "document_type_status": status_by_type,
        "invoice_direction": direction,
        "adjustment_original_type": adjustment_original_type,
        "synthetic": True,
        "seed": seed,
        "filename_code_policy": "random_001_999_unique_per_document_type_no_collision_suffix",
        "count_per_type": count_per_type,
        "requested_count_by_type": effective_counts,
        "valid_count": sum(valid_count_by_type.values()),
        "valid_count_by_type": valid_count_by_type,
        "negative_count": negative_count,
        "negative_cases": negative_by_type,
        "created_at": timestamp.isoformat(),
        "documents": [
            {
                key: value
                for key, value in record.items()
                if key not in {"series", "invoice_number"}
            }
            for record in document_records
        ],
        "export_policy": {
            "full_dataset": "includes source files, scans, canonical data, Ground Truth, manifests and reports",
            "upload_dataset": "includes only original PDF/XML input files; excludes Ground Truth and corrupted samples",
        },
        "full_dataset_archive": f"{batch_id}.zip",
        "upload_dataset_archive": f"{batch_id}-upload.zip",
        "xml_format": "thtax-synthetic-internal-v1",
        "xml_schema_verified": False,
        "notice": (
            "Synthetic data only. Not real tax documents and not valid "
            "for tax/legal use. XML is well-formed internal interchange data, "
            "not a legally verified tax XML schema. Extended schemas are unverified."
        ),
    }

    validation_report = {
        "batch_id": batch_id,
        "total_documents": len(document_records) + negative_count,
        "valid_documents": len(document_records),
        "negative_documents": negative_count,
        "results": validation_records,
    }

    (batch_dir / "batch_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (batch_dir / "validation_report.json").write_text(
        json.dumps(validation_report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    build_dataset_index(batch_dir)

    # Mixed is emitted only when the selected batch explicitly contains all
    # component types; it never silently introduces unrequested document types.
    mixed_manifest = None
    if {"vat_invoice", "sales_invoice", "fee_receipt"}.issubset(set(document_types)):
        mixed_manifest = build_mixed_sample(
            batch_dir=batch_dir,
            company=company,
            seed=seed,
            direction=direction,
            code=secrets.randbelow(999) + 1,
        )

    duplicate_relation = build_duplicate_sample(
        batch_dir,
        code=secrets.randbelow(999) + 1,
    )
    zip_path, upload_path, quality_report = finalize_dataset_quality(
        batch_dir,
        mixed_manifest=mixed_manifest,
        duplicate_relation=duplicate_relation,
    )
    manifest["quality_status"] = quality_report["status"]
    manifest["full_dataset_archive"] = zip_path.name
    manifest["upload_dataset_archive"] = upload_path.name
    (batch_dir / "batch_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    # Rebuild after the final metadata update so the archive is self-contained.
    from .quality_pipeline import create_deterministic_full_archive
    zip_path = create_deterministic_full_archive(batch_dir)
    return Path(zip_path)
