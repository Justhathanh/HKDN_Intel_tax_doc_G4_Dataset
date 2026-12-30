import argparse
import json
import shutil
import sys
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from .exporters import export_pdf, write_bundle, write_corrupted_bundle
from .extended_docs import create_extended_document, write_extended_bundle
from .factory import create_sample_invoice
from .registry import DOCUMENT_TYPE_REGISTRY, get_document_type
from .validation import validate_invoice
from .extended_validation import validate_extended_document
from .bundle_tools import add_adjustment_scenario_xml, add_xml_and_refresh_manifest
from .batch_generator import _build_adjusted_invoice_snapshot
from .model import round_amount
from .thtax_pack import build_pack



def _write_extended_cli_sample(
    document_type: str,
    seed: int,
    batch_dir: Path,
) -> None:
    """Write a complete extended sample, linking adjustment/replacement to a real source."""
    document = create_extended_document(document_type, seed=seed)
    documents_dir = batch_dir / "documents"
    documents_dir.mkdir(parents=True, exist_ok=True)
    document_dir = documents_dir / document.document_id

    if document_type not in {"adjustment_invoice", "replacement_invoice"}:
        validation_errors = validate_extended_document(document)
        if validation_errors:
            raise SystemExit(
                f"{document_type} validation failed: " + "; ".join(validation_errors)
            )
        write_extended_bundle(document, document_dir, seed=seed)
        add_xml_and_refresh_manifest(document_dir, filename=f"{document_type}.xml")
        return

    source_seed = seed + 50_000_000
    source_invoice = create_sample_invoice(source_seed, scenario="valid")
    scenario_id = str(uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"thtax-cli-scenario-{document_type}-{seed}",
    ))
    source_invoice.extra["scenario"] = {
        "scenario_id": scenario_id,
        "role": "original",
        "related_document_type": document_type,
        "related_document_id": document.document_id,
    }

    # A dependent invoice cannot predate the invoice it references.
    source_issue_date = date.fromisoformat(source_invoice.issue_date)
    dependent_issue_date = date.fromisoformat(document.issue_date)
    if dependent_issue_date <= source_issue_date:
        document.issue_date = (source_issue_date + timedelta(days=1)).isoformat()

    # Keep both documents' parties and all source references identical.
    document.issuer_name = source_invoice.seller.name
    document.issuer_tax_code = source_invoice.seller.tax_code
    document.issuer_address = source_invoice.seller.address
    document.recipient_name = source_invoice.buyer.name
    document.recipient_tax_code = source_invoice.buyer.tax_code
    document.recipient_address = source_invoice.buyer.address
    document.metadata.update({
        "scenario_id": scenario_id,
        "role": "adjustment" if document_type == "adjustment_invoice" else "replacement",
        "root_invoice_type": "vat_invoice",
        "references_document_id": source_invoice.document_id,
        "reference_series": source_invoice.series,
        "reference_invoice_number": source_invoice.invoice_number,
        "reference_issue_date": source_invoice.issue_date,
    })

    if document_type == "adjustment_invoice":
        adjustment_subtotal = round_amount(source_invoice.grand_total * Decimal("0.05"))
        vat_amount = round_amount(adjustment_subtotal * Decimal("0.08"))
        direction = "decrease" if seed % 2 == 0 else "increase"
        signed_delta = adjustment_subtotal + vat_amount
        if direction == "decrease":
            signed_delta = -signed_delta
        document.title = "HÓA ĐƠN GTGT ĐIỀU CHỈNH"
        document.metadata.update({
            "reason": f"Điều chỉnh {direction} theo bộ dữ liệu giả lập {scenario_id}",
            "adjustment_direction": direction,
            "adjustment_delta_signed": signed_delta,
            "subtotal": adjustment_subtotal,
            "vat_amount": vat_amount,
            "scenario_expected": {
                "original_total": source_invoice.grand_total,
                "adjustment_delta": signed_delta,
                "final_total": source_invoice.grand_total + signed_delta,
                "rule": "original_total_plus_signed_adjustment",
            },
        })
        document.items = [{
            "name": f"Khoản điều chỉnh {direction} theo {scenario_id}",
            "unit": "Khoản",
            "quantity": Decimal("1"),
            "unit_price": adjustment_subtotal,
            "amount": adjustment_subtotal,
        }]
        document.total_amount = adjustment_subtotal + vat_amount
        adjusted_snapshot = _build_adjusted_invoice_snapshot(source_invoice, document)
    else:
        document.title = "HÓA ĐƠN GTGT THAY THẾ"
        document.metadata.update({
            "reason": (
                f"Thay thế toàn bộ hóa đơn {source_invoice.series}-"
                f"{source_invoice.invoice_number}; dữ liệu sai giả lập"
            ),
            "replacement_mode": "replace_entire_original",
            "scenario_expected": {
                "original_total": source_invoice.grand_total,
                "replacement_total": document.total_amount,
                "final_total": document.total_amount,
                "rule": "replacement_supersedes_original_not_additive",
            },
        })
        adjusted_snapshot = None

    source_errors = validate_invoice(source_invoice)
    if source_errors:
        raise SystemExit("Source invoice validation failed: " + "; ".join(source_errors))
    dependent_errors = validate_extended_document(document)
    if dependent_errors:
        raise SystemExit(
            f"{document_type} validation failed: " + "; ".join(dependent_errors)
        )

    source_dir = documents_dir / source_invoice.document_id
    write_bundle(source_invoice, source_dir)
    add_xml_and_refresh_manifest(source_dir, filename="source_invoice.xml")

    write_extended_bundle(document, document_dir, seed=seed)
    if adjusted_snapshot is not None:
        (document_dir / "adjusted_state.json").write_text(
            json.dumps(adjusted_snapshot.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        export_pdf(adjusted_snapshot, document_dir / "adjusted_state.pdf")

    add_adjustment_scenario_xml(
        batch_dir=batch_dir,
        root_document_id=source_invoice.document_id,
        adjusted_document_id=document.document_id,
        scenario_id=scenario_id,
        filename=f"{document_type}_scenario.xml",
        scenario_type=document_type,
        adjusted_snapshot=(
            adjusted_snapshot.to_dict() if adjusted_snapshot is not None else None
        ),
    )

def main():
    parser = argparse.ArgumentParser(description="Generate synthetic Vietnamese tax document dataset")
    parser.add_argument(
        "--document-type",
        type=str,
        default="vat_invoice",
        help="Loại chứng từ cần tạo (mặc định: vat_invoice; 'all' để tạo tất cả loại Supported – Core)",
    )
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=Path("datasets/samples"))
    parser.add_argument("--include-negative", action="store_true", help="Sinh thêm mẫu lỗi nghiệp vụ và lỗi định dạng")
    parser.add_argument("--allow-unverified", action="store_true", help="Cho phép sinh chứng từ mở rộng chưa xác minh schema")
    parser.add_argument("--zip", action="store_true", help="Đóng gói thư mục kết quả thành file .zip sau khi sinh xong")
    parser.add_argument("--name", type=str, default=None, help="Tên thư mục và file zip xuất ra")
    parser.add_argument("--thtax-acceptance", action="store_true", help="Sinh THTAX Acceptance pack giống tab Streamlit THTAX Acceptance")
    parser.add_argument("--company-id", default="company-a", help="Mã công ty cho THTAX Acceptance")
    parser.add_argument("--company-name", default="Công ty giả lập THTAX", help="Tên pháp lý công ty")
    parser.add_argument("--company-tax-code", default="9911112222", help="Mã số thuế công ty giả lập")
    parser.add_argument("--company-address", default="Địa chỉ giả lập", help="Địa chỉ công ty giả lập")
    args = parser.parse_args()

    if args.thtax_acceptance:
        company = {
            "id": args.company_id,
            "name": args.company_name,
            "legal_name": args.company_name,
            "tax_code": args.company_tax_code,
            "address": args.company_address,
        }
        output_root = args.output
        output_root.mkdir(parents=True, exist_ok=True)
        out = build_pack(company, output_root, count=max(2, args.count), seed=args.seed)
        upload_archive = out.parent / f"{out.name}-upload.zip"
        full_archive = out.with_suffix(".zip")
        report = json.loads((out / "validation_report.json").read_text(encoding="utf-8"))
        print(f"THTAX Acceptance dataset -> {out}")
        print(f"Upload ZIP -> {upload_archive}")
        print(f"Full Dataset ZIP -> {full_archive}")
        print(f"Validation -> {report.get('status')} ({report.get('checks_passed')} passed / {report.get('checks_failed')} failed)")
        return

    if len(sys.argv) == 1:
        print("=== THTAX - TRÌNH SINH DỮ LIỆU CHỨNG TỪ GIẢ LẬP ===")
        raw_type = input("1. Loại chứng từ ('vat_invoice' hoặc 'all' cho tất cả loại Supported) [mặc định: vat_invoice]: ").strip()
        if raw_type:
            args.document_type = raw_type

        raw_count = input("2. Số lượng chứng từ hợp lệ mỗi loại [mặc định: 5]: ").strip()
        args.count = int(raw_count) if raw_count.isdigit() and int(raw_count) > 0 else 5

        raw_neg = input("3. Có tạo kèm hóa đơn lỗi & file hỏng không? (y/n) [mặc định: y]: ").strip().lower()
        args.include_negative = raw_neg != "n"

        raw_zip = input("4. Có đóng gói thành file .zip luôn không? (y/n) [mặc định: y]: ").strip().lower()
        args.zip = raw_zip != "n"

        raw_name = input("5. Đặt tên cho thư mục & file zip [Enter để dùng mặc định]: ").strip()
        if raw_name:
            args.name = raw_name
        print("-" * 50)

    if args.count < 1:
        parser.error("--count must be >= 1")

    if args.document_type != "all":
        try:
            doc_spec = get_document_type(args.document_type)
        except KeyError:
            valid_keys = ", ".join(
                list(DOCUMENT_TYPE_REGISTRY.keys()) + ["all"]
            )
            parser.error(
                f"Invalid --document-type '{args.document_type}'. Available: {valid_keys}"
            )

        if doc_spec.status == "planned":
            parser.error(
                f"Document type '{args.document_type}' is planned and not available yet."
            )

        if doc_spec.status == "unsupported":
            parser.error(
                f"Document type '{args.document_type}' is unsupported."
            )

        if doc_spec.status == "in_progress":
            parser.error(
                f"Document type '{args.document_type}' is still in progress."
            )

        if doc_spec.status == "needs_review" and not args.allow_unverified:
            parser.error(
                f"Document type '{args.document_type}' requires review. "
                f"Pass --allow-unverified to generate reference samples."
            )

    dataset_id = args.name if args.name else f"thtax-dataset-seed{args.seed}"
    batch_dir = args.output / dataset_id
    documents_dir = batch_dir / "documents"
    documents_dir.mkdir(parents=True, exist_ok=True)
    seen_references: set[tuple[str, str]] = set()

    # Sinh Hóa đơn GTGT chuẩn MVP (vat_invoice)
    if args.document_type in ("vat_invoice", "all"):
        for i in range(args.count):
            seed = args.seed + i
            invoice = create_sample_invoice(seed, scenario="valid")
            errors = validate_invoice(invoice, seen_references=seen_references)
            if errors:
                raise SystemExit("; ".join(errors))
            seen_references.add((invoice.series, invoice.invoice_number))
            invoice_dir = documents_dir / invoice.document_id
            write_bundle(invoice, invoice_dir)
            add_xml_and_refresh_manifest(invoice_dir, filename="vat_invoice.xml")
            print(f"Generated VALID {invoice.document_id} -> {batch_dir}")

        if args.include_negative:
            negative_cases = [
                "missing_buyer_name",
                "invalid_tax_code",
                "negative_qty",
                "duplicate_reference",
                "non_tax_document",
            ]
            for j, error_kind in enumerate(negative_cases):
                bad_seed = args.seed + 1000 + j
                bad_inv = create_sample_invoice(bad_seed, scenario="invalid_business", error_kind=error_kind)
                if error_kind == "duplicate_reference" and seen_references:
                    first_series, first_num = next(iter(seen_references))
                    bad_inv.series = first_series
                    bad_inv.invoice_number = first_num
                bad_errors = validate_invoice(bad_inv, seen_references=seen_references)
                bad_dir = documents_dir / bad_inv.document_id
                write_bundle(bad_inv, bad_dir, validation_errors=bad_errors)
                add_xml_and_refresh_manifest(bad_dir, filename="vat_invoice.xml")
                print(f"Generated INVALID ({error_kind}) {bad_inv.document_id} -> {batch_dir}")

            for case in ("empty_pdf", "fake_pdf_text", "malformed_xml"):
                write_corrupted_bundle(documents_dir / f"corrupted-{case}", case_name=case)
                print(f"Generated CORRUPTED {case} -> {batch_dir}")

    # Sinh các loại chứng từ mở rộng
    ext_types = []

    if args.document_type == "all":
        ext_types = [
            key
            for key, spec in DOCUMENT_TYPE_REGISTRY.items()
            if key != "vat_invoice"
            and (
                spec.status == "supported"
                or (
                    spec.status == "needs_review"
                    and args.allow_unverified
                )
            )
        ]

    elif args.document_type != "vat_invoice":
        ext_types = [args.document_type]

    for idx, ext_type in enumerate(ext_types):
        for i in range(args.count):
            ext_seed = args.seed + (idx + 1) * 100 + i
            _write_extended_cli_sample(
                document_type=ext_type,
                seed=ext_seed,
                batch_dir=batch_dir,
            )
            print(
                f"Generated CORE ({ext_type}) "
                f"seed={ext_seed} -> {batch_dir}"
            )

    if args.zip:
        zip_path = shutil.make_archive(str(batch_dir), "zip", root_dir=str(batch_dir))
        print(f"Packaged ZIP archive -> {zip_path}")


if __name__ == "__main__":
    main()