"""Đóng gói bộ kiểm thử cho repo chính THTax (XML HDon, PDF 2 bố cục, scan, ảnh, ca lỗi, đáp án)."""
from __future__ import annotations

import csv
import hashlib
import json
import random
import re
from collections import Counter
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath

import pymupdf
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from .exporters import _register_fonts, export_pdf, write_bundle
from .extended_docs import create_extended_document, render_extended_pdf
from .factory import create_sample_invoice, mutate_invoice
from .model import Party
from .registry import DOCUMENT_TYPE_REGISTRY
from .extended_validation import validate_extended_document

WATERMARK = "DỮ LIỆU GIẢ LẬP - KHÔNG CÓ GIÁ TRỊ PHÁP LÝ"
OTHER_TAX_IDS = ("9977777777", "9988888888")
COLUMNS = [
    "sample_id", "file", "case", "expected", "expected_document_type",
    "expected_triage", "expected_error", "duplicate_of", "scenario_id",
    "ground_truth_json", "observed_values_json", "intentional_errors_json",
    "direction", "layout", "invoice_form", "invoice_series", "invoice_number",
    "issue_date", "seller_name", "seller_tax_id", "seller_address",
    "buyer_name", "buyer_tax_id", "buyer_address", "currency",
    "line_items_json", "vat_rates_json", "net_total", "tax_total", "gross_total",
]

CASE_DOCUMENT_TYPES = {
    "xml": "vat_invoice",
    "pdf_digital": "vat_invoice",
    "pdf_scan": "vat_invoice",
    "image_blur": "vat_invoice",
    "image_png": "vat_invoice",
    "boundary_valid": "vat_invoice",
    "related_pair": "vat_invoice",
    "duplicate": "vat_invoice",
    "wrong_entity": "vat_invoice",
    "submission_receipt": "submission_receipt",
    "tax_notice": "tax_notice",
    "unknown": "unknown",
    "mixed_pack": "mixed_document",
    "unsafe": "invalid_input",
}

CASE_TRIAGE = {
    "xml": "ACCEPT",
    "pdf_digital": "ACCEPT",
    "pdf_scan": "ACCEPT",
    "image_blur": "ACCEPT",
    "image_png": "ACCEPT",
    "boundary_valid": "ACCEPT",
    "related_pair": "ACCEPT",
    "duplicate": "DUPLICATE",
    "wrong_entity": "NEEDS_RESUBMISSION",
    "submission_receipt": "IRRELEVANT",
    "tax_notice": "IRRELEVANT",
    "unknown": "IRRELEVANT",
    "mixed_pack": "NEEDS_RESUBMISSION",
    "unsafe": "INVALID",
}

INVALID_TRIAGE = {
    "invalid_tax_code": "INVALID",
    "invalid_vat_rate": "INVALID",
    "missing_buyer_name": "NEEDS_RESUBMISSION",
    "negative_qty": "INVALID",
}

XML_EXTRACTABLE_FIELDS = {
    "invoice_form", "invoice_series", "invoice_number", "issue_date",
    "seller_name", "seller_tax_id", "seller_address",
    "buyer_name", "buyer_tax_id", "buyer_address", "currency",
    "net_total", "tax_total", "gross_total",
}


def invoice_for(company: dict, direction: str, seed: int):
    inv = create_sample_invoice(seed, scenario="valid")
    party = Party(name=company["legal_name"], address=company.get("address", ""), tax_code=company["tax_code"])
    if direction == "incoming":
        inv.buyer = party
    else:
        inv.seller = party
    return inv


def truth(inv) -> dict:
    line_items = [
        {
            "description": line.name,
            "unit": line.unit,
            "quantity": str(line.quantity),
            "unit_price": str(line.unit_price),
            "net_amount": str(line.amount),
            "vat_rate": str(line.vat_rate),
            "vat_amount": str(line.vat_amount),
        }
        for line in inv.lines
    ]
    return {
        "invoice_form": inv.form_number,
        "invoice_series": inv.series,
        "invoice_number": inv.invoice_number,
        "issue_date": str(inv.issue_date),
        "seller_name": inv.seller.name,
        "seller_tax_id": inv.seller.tax_code,
        "seller_address": inv.seller.address,
        "buyer_name": inv.buyer.name,
        "buyer_tax_id": inv.buyer.tax_code,
        "buyer_address": inv.buyer.address,
        "currency": inv.currency,
        "line_items_json": json.dumps(line_items, ensure_ascii=False, sort_keys=True),
        "vat_rates_json": json.dumps(
            sorted({str(line.vat_rate) for line in inv.lines}),
            ensure_ascii=False,
        ),
        "net_total": str(inv.subtotal),
        "tax_total": str(inv.vat_total),
        "gross_total": str(inv.grand_total),
    }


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


def _document_id_map(rows: list[dict], seed: int = 42) -> dict[str, str]:
    """Assign stable type-prefixed IDs with a seeded, unique three-digit code."""
    counters: Counter[str] = Counter()
    assigned: dict[tuple[str, str], str] = {}
    result: dict[str, str] = {}
    rng = random.Random(seed)
    used_codes: dict[str, set[int]] = {}

    type_prefixes = {
        "vat_invoice": "tax_invoice",
        "sales_invoice": "sales_invoice",
        "adjustment_invoice": "adjustment_invoice",
        "replacement_invoice": "replacement_invoice",
        "pit_withholding": "pit_withholding",
        "fee_receipt": "fee_receipt",
        "state_budget_payment": "state_budget_payment",
        "tax_notice": "tax_notice",
        "submission_receipt": "submission_receipt",
    }

    def identity(row: dict) -> tuple[str, str]:
        rel = PurePosixPath(row["file"])
        parts = rel.parts
        case = row.get("case", "")
        if case == "duplicate":
            return "DUP", row.get("scenario_id") or rel.parent.as_posix()
        if case == "mixed_pack":
            return "mixed", rel.as_posix()
        if case == "related_pair":
            return "tax_invoice", row.get("scenario_id") or rel.parent.as_posix()
        if parts[0] == "documents":
            return type_prefixes.get(row.get("expected_document_type"), "tax_invoice"), parts[1]
        if parts[0] == "business-invalid":
            return "tax_invoice", row.get("scenario_id") or rel.stem
        if parts[0] == "entity":
            return "tax_invoice", row.get("scenario_id") or rel.stem
        if parts[0] == "receipt":
            return "submission_receipt", rel.as_posix()
        if parts[0] == "notice":
            return "tax_notice", rel.as_posix()
        if parts[0] == "unknown":
            return "unknown_document", rel.as_posix()
        if parts[0] == "unsafe":
            return "invalid_input", rel.as_posix()
        if parts[0] == "boundary":
            return "tax_invoice", rel.as_posix()
        return type_prefixes.get(row.get("expected_document_type"), "document"), rel.as_posix()

    for row in rows:
        prefix, logical_key = identity(row)
        key = (prefix, logical_key)
        if key not in assigned:
            if prefix == "DUP":
                counters[prefix] += 1
                assigned[key] = f"duplicated_{counters[prefix]:03d}"
            elif prefix == "mixed":
                counters[prefix] += 1
                assigned[key] = f"mixed{counters[prefix]:03d}"
            else:
                used = used_codes.setdefault(prefix, set())
                if len(used) >= 999:
                    raise ValueError(f"Dataset exceeds the 999 unique IDs available for {prefix}")
                code = rng.randint(1, 999)
                while code in used:
                    code = rng.randint(1, 999)
                used.add(code)
                assigned[key] = f"{prefix}{code:03d}"
        result[row["file"]] = assigned[key]
    return result


def _artifact_filename(row: dict, document_id: str) -> str:
    suffix = Path(row["file"]).suffix.lower()
    if row.get("case") == "pdf_scan":
        stem = f"{document_id}_scan"
    elif row.get("case") == "pdf_digital" and row.get("layout") == "B":
        stem = f"{document_id}-layout-b"
    else:
        stem = document_id
    return f"{stem}{suffix}"


def _upload_input_path(row: dict, document_id: str) -> str:
    filename = _artifact_filename(row, document_id)
    case = row.get("case", "")
    if case == "unknown":
        return f"inputs/unknown_documents/{filename}"
    if case.startswith("business_invalid_") or case == "unsafe":
        return f"inputs/Invalid/{filename}"
    return f"inputs/{document_id}/{filename}"


def _write_full_dataset_archive(out: Path, rows: list[dict], document_ids: dict[str, str],
                                hashes: dict[str, str], report: dict) -> None:
    """Write the published Full Dataset ZIP with document-centric paths and separate GT catalogs."""
    archive_path = out.with_suffix(".zip")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "dataset"
        docs_dir, mixed_dir, duplicate_dir, invalid_dir, unknown_dir, gt_dir = (
            root / "documents", root / "mixed", root / "DUP",
            root / "Invalid", root / "unknown_documents", root / "ground_truth"
        )
        for directory in (docs_dir, mixed_dir, duplicate_dir, invalid_dir, unknown_dir, gt_dir):
            directory.mkdir(parents=True, exist_ok=True)

        artifact_paths: dict[str, str] = {}
        grouped: dict[str, list[dict]] = {}
        invalid_group_names: dict[str, str] = {}
        duplicate_relationships: dict[str, list[dict]] = {}
        for row in rows:
            doc_id = document_ids[row["file"]]
            grouped.setdefault(doc_id, []).append(row)
            suffix = Path(row["file"]).suffix.lower()
            if row.get("case") == "mixed_pack":
                rel = f"mixed/{doc_id}/{doc_id}{suffix}"
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(out / "files" / row["file"], target)
            elif row.get("case") == "duplicate":
                rel = f"DUP/{doc_id}/{doc_id}{suffix}"
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(out / "files" / row["file"], target)
                duplicate_relationships.setdefault(doc_id, []).append({
                    "sample_id": row["sample_id"],
                    "duplicate_of_sample_id": next(
                        (item["sample_id"] for item in rows if item["file"] == row.get("duplicate_of")), None
                    ),
                    "source_file": artifact_paths.get(row.get("duplicate_of", ""), ""),
                    "source_document_id": document_ids.get(row.get("duplicate_of", "")),
                    "duplicate_file": rel,
                    "sha256": hashes[row["file"]],
                })
            elif row.get("case") == "unknown":
                rel = f"unknown_documents/{doc_id}{suffix}"
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(out / "files" / row["file"], target)
            elif row.get("case", "").startswith("business_invalid_") or row.get("case") == "unsafe":
                invalid_name = invalid_group_names.setdefault(
                    doc_id, f"invalid_{len(invalid_group_names) + 1:03d}"
                )
                rel = f"Invalid/{invalid_name}{suffix}"
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(out / "files" / row["file"], target)
            else:
                rel = f"documents/{doc_id}/{_artifact_filename(row, doc_id)}"
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(out / "files" / row["file"], target)
            artifact_paths[row["file"]] = rel

        for doc_id, relationships in duplicate_relationships.items():
            relationship_path = root / "DUP" / doc_id / "relationship.json"
            relationship_path.write_text(
                json.dumps({"group_id": doc_id, "duplicates": relationships},
                           ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        for doc_id, items in grouped.items():
            if items[0].get("case") == "mixed_pack":
                pdf_rel = artifact_paths[items[0]["file"]]
                (root / pdf_rel).parent.joinpath("manifest.json").write_text(
                    json.dumps({"document_id": doc_id, "artifacts": [pdf_rel]}, indent=2),
                    encoding="utf-8",
                )

        # Every ordinary logical document gets its own manifest.
        # Mixed and duplicate samples already have their specialized manifests.
        for doc_id, items in sorted(grouped.items()):
            case = items[0].get("case")
            if case in {"mixed_pack", "duplicate", "unknown", "unsafe"} or case.startswith("business_invalid_"):
                continue

            document_root = root / "documents" / doc_id
            document_root.mkdir(parents=True, exist_ok=True)
            document_manifest = {
                "document_id": doc_id,
                "document_type": items[0].get("expected_document_type", "unknown"),
                "sample_ids": [item["sample_id"] for item in items],
                "artifacts": sorted(
                    artifact_paths[item["file"]] for item in items
                ),
            }
            (document_root / "manifest.json").write_text(
                json.dumps(document_manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        documents_gt = []
        fields_gt = []
        classification_gt = []
        relationships_gt = []
        pages_gt = []
        index_rows = []
        for doc_id, items in sorted(grouped.items()):
            paths = [artifact_paths[item["file"]] for item in items]
            documents_gt.append({
                "document_id": doc_id,
                "document_type": items[0].get("expected_document_type", "unknown"),
                "artifacts": paths,
            })
            for item in items:
                expected = json.loads(item.get("ground_truth_json") or "{}")
                fields_gt.append({"document_id": doc_id, "sample_id": item["sample_id"], "fields": expected})
                classification_gt.append({
                    "document_id": doc_id, "sample_id": item["sample_id"],
                    "document_type": item.get("expected_document_type", "unknown"),
                    "expected_triage": item.get("expected_triage", ""),
                })
                index_rows.append({
                    "document_id": doc_id, "sample_id": item["sample_id"],
                    "path": artifact_paths[item["file"]], "sha256": hashes[item["file"]],
                })
                if item.get("duplicate_of"):
                    relationships_gt.append({
                        "type": "duplicate", "document_id": doc_id,
                        "source_file": artifact_paths.get(item["duplicate_of"], ""),
                        "source_document_id": document_ids.get(item["duplicate_of"]),
                    })
                if item.get("scenario_id") == "PAIR-001":
                    relationships_gt.append({"type": "related", "scenario_id": "PAIR-001",
                                             "document_id": doc_id, "path": artifact_paths[item["file"]]})
                source = out / "files" / item["file"]
                if source.suffix.lower() == ".pdf":
                    try:
                        with pymupdf.open(source) as pdf:
                            pages_gt.append({"document_id": doc_id, "sample_id": item["sample_id"],
                                             "page_count": pdf.page_count, "path": artifact_paths[item["file"]]})
                    except Exception:
                        pass

        catalogs = {
            "documents.json": documents_gt,
            "fields.json": fields_gt,
            "classification.json": classification_gt,
            "relationships.json": relationships_gt,
            "pages.json": pages_gt,
        }
        for filename, payload in catalogs.items():
            (gt_dir / filename).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        import csv as csv_module
        with (root / "dataset_index.csv").open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv_module.DictWriter(handle, fieldnames=["document_id", "sample_id", "path", "sha256"])
            writer.writeheader()
            writer.writerows(index_rows)
        (root / "manifest.json").write_text(json.dumps({
            "dataset_id": out.name, "profile": "THTAX_ACCEPTANCE", "synthetic": True,
            "artifact_count": len(rows), "document_count": len(grouped),
            "files": artifact_paths,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        (root / "validation_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(root.parent).as_posix())

    # Refuse to publish a Full ZIP whose paths or catalog references do not resolve.
    with zipfile.ZipFile(archive_path) as archive:
        names = set(archive.namelist())
        required = {
            "dataset/manifest.json", "dataset/dataset_index.csv",
            "dataset/validation_report.json",
            "dataset/ground_truth/documents.json", "dataset/ground_truth/fields.json",
            "dataset/ground_truth/classification.json",
            "dataset/ground_truth/relationships.json", "dataset/ground_truth/pages.json",
        }
        if not required.issubset(names) or any(not name.startswith("dataset/") for name in names):
            raise RuntimeError("Full Dataset ZIP does not match the dataset/ root contract")
        full_manifest = json.loads(archive.read("dataset/manifest.json").decode("utf-8"))
        missing_artifacts = [
            path for path in full_manifest.get("files", {}).values()
            if f"dataset/{path}" not in names
        ]
        if missing_artifacts:
            raise RuntimeError(f"Full Dataset ZIP manifest references missing paths: {missing_artifacts[:10]}")

        naming_errors = []
        for name in names:
            if not name.startswith("dataset/documents/") or name.endswith("/"):
                continue
            parts = PurePosixPath(name).parts
            if len(parts) != 4:
                naming_errors.append(name)
                continue
            folder, filename = parts[2], parts[3]
            if filename in {"relationship.json", "manifest.json"}:
                continue
            stem = PurePosixPath(filename).stem
            if stem not in {folder, f"{folder}_scan", f"{folder}-layout-b"} and not (
                stem.startswith(f"{folder}_page_") and stem.removeprefix(f"{folder}_page_").isdigit()
            ):
                naming_errors.append(name)
            if not re.fullmatch(
                r"(?:tax_invoice|sales_invoice|adjustment_invoice|replacement_invoice|pit_withholding|fee_receipt|state_budget_payment|tax_notice|submission_receipt|unknown_document|invalid_input|document)\d{3}",
                folder,
            ):
                naming_errors.append(name)
        if naming_errors:
            raise RuntimeError(f"Full Dataset ZIP contains non-canonical document names: {naming_errors[:10]}")

        invalid_paths = [name for name in names if name.startswith("dataset/Invalid/") and not name.endswith("/")]
        unknown_paths = [name for name in names if name.startswith("dataset/unknown_documents/") and not name.endswith("/")]
        duplicate_paths = [name for name in names if name.startswith("dataset/DUP/") and not name.endswith("/")]
        if any(len(PurePosixPath(name).parts) != 3 for name in invalid_paths):
            raise RuntimeError("Invalid samples must be flat inside dataset/Invalid/")
        if any(len(PurePosixPath(name).parts) != 3 for name in unknown_paths):
            raise RuntimeError("Unknown-document samples must be flat inside dataset/unknown_documents/")
        if any(
            len(PurePosixPath(name).parts) != 4
            or not re.fullmatch(r"duplicated_\d{3}", PurePosixPath(name).parts[2])
            for name in duplicate_paths
        ):
            raise RuntimeError("Duplicate samples must use dataset/DUP/duplicated_NNN/<artifact>")

        for catalog in ("documents.json", "pages.json", "relationships.json"):
            payload = json.loads(archive.read(f"dataset/ground_truth/{catalog}").decode("utf-8"))
            if catalog == "documents.json":
                refs = [path for item in payload for path in item.get("artifacts", [])]
            elif catalog == "pages.json":
                refs = [item.get("path") for item in payload if item.get("path")]
            else:
                refs = [
                    value
                    for item in payload
                    for value in (item.get("source_file"), item.get("path"))
                    if value
                ]
            unresolved = [path for path in refs if f"dataset/{path}" not in names]
            if unresolved:
                raise RuntimeError(f"Ground Truth {catalog} references missing paths: {unresolved[:10]}")

        for relationship_path in (name for name in names if name.endswith("/relationship.json")):
            relationship = json.loads(archive.read(relationship_path).decode("utf-8"))
            source_file = relationship.get("source_file")
            if source_file and f"dataset/{source_file}" not in names:
                raise RuntimeError(
                    f"Relationship {relationship_path} references missing source: {source_file}"
                )


def build_pack(company: dict, output_root: Path, count: int = 10, seed: int = 42, selected_types: list[str] | None = None) -> Path:
    """Sinh bộ kiểm thử cho một pháp nhân. Trả về thư mục; ZIP upload và ZIP đầy đủ nằm cạnh nó."""
    if count < 1:
        raise ValueError("count phải từ 1 trở lên")
    if selected_types is not None:
        selected_types = list(dict.fromkeys(selected_types))
        invalid_types = [
            key for key in selected_types
            if key not in DOCUMENT_TYPE_REGISTRY
            or DOCUMENT_TYPE_REGISTRY[key].status != "supported"
        ]
        if not selected_types or invalid_types:
            raise ValueError(f"Loại chứng từ không hợp lệ hoặc chưa supported: {invalid_types or selected_types}")
    # Keep the directory name Windows-safe. The full selection is recorded in manifest.json.
    selection_key = ",".join(sorted(selected_types or ["legacy-acceptance"]))
    config_digest = hashlib.sha256(
        f"{company['id']}|{seed}|{count}|{selection_key}".encode("utf-8")
    ).hexdigest()[:10]
    company_slug = re.sub(r"[^A-Za-z0-9_-]+", "-", str(company["id"])).strip("-_")[:20] or "company"
    name = f"thtax-{company_slug}-s{seed}-n{count}-{config_digest}"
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

    def record(
        rel: str,
        case: str,
        expected: str,
        inv=None,
        direction="",
        layout="",
        ground_truth: dict | None = None,
        expected_error: str = "",
        duplicate_of: str = "",
        scenario_id: str = "",
        available_fields: set[str] | None = None,
        expected_document_type_override: str | None = None,
    ):
        observed_values = (
            ground_truth or {}
            if expected_document_type_override
            else truth(inv) if inv else {}
        )
        expected_values = ground_truth if ground_truth is not None else observed_values
        if available_fields is not None:
            observed_values = {
                key: value for key, value in observed_values.items()
                if key in available_fields
            }
            expected_values = {
                key: value for key, value in expected_values.items()
                if key in available_fields
            }
        if expected_document_type_override:
            document_type = expected_document_type_override
            expected_triage = "ACCEPT"
        elif case.startswith("business_invalid_"):
            error_kind = case.removeprefix("business_invalid_")
            document_type = "vat_invoice"
            expected_triage = INVALID_TRIAGE.get(error_kind, "NEEDS_RESUBMISSION")
            expected_error = expected_error or error_kind
        else:
            document_type = CASE_DOCUMENT_TYPES.get(case, "unknown")
            expected_triage = CASE_TRIAGE.get(case, "NEEDS_RESUBMISSION")

        differences = {
            key: {"expected": expected_values.get(key), "observed": observed_values.get(key)}
            for key in sorted(set(expected_values) | set(observed_values))
            if expected_values.get(key) != observed_values.get(key)
        }
        rows.append({
            "sample_id": f"SAMPLE-{len(rows) + 1:05d}",
            "file": rel,
            "case": case,
            "expected": expected,
            "expected_document_type": document_type,
            "expected_triage": expected_triage,
            "expected_error": expected_error,
            "duplicate_of": duplicate_of,
            "scenario_id": scenario_id,
            "ground_truth_json": json.dumps(expected_values, ensure_ascii=False, sort_keys=True),
            "observed_values_json": json.dumps(observed_values, ensure_ascii=False, sort_keys=True),
            "intentional_errors_json": json.dumps(differences, ensure_ascii=False, sort_keys=True),
            "direction": direction,
            "layout": layout,
            **{key: value for key, value in expected_values.items() if key in COLUMNS},
        })

    include_vat_baseline = selected_types is None or "vat_invoice" in selected_types
    next_seed = iter(range(seed * 1000, seed * 1000 + 100_000))

    def extended_xml(document: dict) -> bytes:
        """Serialize a synthetic canonical record to an internal, non-official XML format."""
        root = ET.Element("SyntheticTaxDocument", {
            "document_type": str(document.get("document_type", "unknown")),
            "schema_verified": "false",
        })

        def append_value(parent, key: str, value):
            safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", str(key))
            node = ET.SubElement(parent, safe_key or "field")
            if isinstance(value, dict):
                for child_key, child_value in sorted(value.items()):
                    append_value(node, child_key, child_value)
            elif isinstance(value, list):
                for child_value in value:
                    append_value(node, "Item", child_value)
            elif value is not None:
                node.text = str(value)

        for key, value in sorted(document.items()):
            if key != "document_type":
                append_value(root, key, value)
        ET.indent(root)
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    if include_vat_baseline:
        with tempfile.TemporaryDirectory() as tmp:
            for direction in ("incoming", "outgoing"):
                for i in range(count):
                    # Mọi định dạng trong cùng folder phải biểu diễn cùng một chứng từ.
                    inv = invoice_for(company, direction, next(next_seed))
                    doc_id = f"vat-{direction}-{i + 1:03d}"
                    xml_rel = f"documents/{doc_id}/{doc_id}.xml"
                    path_of(xml_rel).write_bytes(hdon_xml(inv))
                    record(xml_rel, "xml", "extract", inv, direction, "tct-hdon-v1",
                           available_fields=XML_EXTRACTABLE_FIELDS)

                    for layout in ("A", "B"):
                        # Layout A is the canonical PDF referenced by mixed-document generation.
                        # Layout B is a separate representation with its own collision-safe identity.
                        stem = doc_id if layout == "A" else f"{doc_id}-layout-b"
                        rel = f"documents/{doc_id}/{stem}.pdf"
                        (export_pdf if layout == "A" else layout_b)(inv, path_of(rel))
                        record(rel, "pdf_digital", "extract", inv, direction, layout)

                    bundle = Path(tmp) / doc_id
                    write_bundle(inv, bundle)
                    for source, suffix, case in (
                        ("invoice_scan.pdf", "_scan.pdf", "pdf_scan"),
                        ("images/page-001.png", ".png", "image_png"),
                        ("images/page-001_blur.jpg", ".jpg", "image_blur"),
                    ):
                        rel = f"documents/{doc_id}/{doc_id}{suffix}"
                        shutil.copy(bundle / source, path_of(rel))
                        record(rel, case, "extract", inv, direction, "A")

    # Explicitly selected Core document types: one canonical record -> PDF, PNG and XML.
    # VAT is already covered by the acceptance baseline above.
    for type_key in (selected_types or []):
        if type_key == "vat_invoice":
            continue
        for direction in ("incoming", "outgoing"):
            for index in range(count):
                current_seed = next(next_seed)
                document = create_extended_document(type_key, seed=current_seed)
                company_party = {
                    "name": company["legal_name"],
                    "tax_code": company["tax_code"],
                    "address": company.get("address", ""),
                }
                if type_key in {"sales_invoice", "adjustment_invoice", "replacement_invoice"}:
                    company_role = "recipient" if direction == "incoming" else "issuer"
                elif type_key in {"state_budget_payment", "tax_notice", "fee_receipt"}:
                    company_role = "recipient"
                elif type_key == "pit_withholding":
                    company_role = "issuer"
                else:
                    raise ValueError(f"No company-role contract defined for {type_key}")
                for field, value in company_party.items():
                    setattr(document, f"{company_role}_{field}", value)

                validation_errors = validate_extended_document(document)
                if validation_errors:
                    raise RuntimeError(
                        f"Selected Core {type_key} failed validation: "
                        + "; ".join(validation_errors)
                    )
                canonical = document.to_dict()
                metadata = canonical.get("metadata", {})
                selected_ground_truth = {
                    **canonical,
                    "invoice_form": (
                        metadata.get("form_number")
                        or metadata.get("form_code")
                        or metadata.get("display_form_code")
                        or metadata.get("template_code")
                        or ""
                    ),
                    "invoice_series": (
                        metadata.get("series")
                        or metadata.get("serial")
                        or metadata.get("form_symbol")
                        or document.reference_code
                    ),
                    "invoice_number": (
                        metadata.get("invoice_number")
                        or metadata.get("receipt_number")
                        or metadata.get("certificate_number")
                        or metadata.get("notice_number")
                        or document.reference_code
                    ),
                    "issue_date": document.issue_date,
                    "seller_name": document.issuer_name,
                    "seller_tax_id": document.issuer_tax_code,
                    "seller_address": document.issuer_address,
                    "buyer_name": document.recipient_name,
                    "buyer_tax_id": document.recipient_tax_code,
                    "buyer_address": document.recipient_address,
                    "currency": document.currency,
                    "line_items_json": json.dumps(canonical.get("items", []), ensure_ascii=False, sort_keys=True),
                    "vat_rates_json": json.dumps(
                        metadata.get("vat_breakdown", metadata.get("tax_rate", [])),
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    "net_total": str(document.total_amount),
                    "tax_total": str(metadata.get("vat_amount", metadata.get("withheld_tax", "0"))),
                    "gross_total": str(document.total_amount),
                }
                logical_id = f"{type_key}-selected-{direction}-{index + 1:03d}"
                pdf_rel = f"documents/{logical_id}/{logical_id}.pdf"
                png_rel = f"documents/{logical_id}/{logical_id}.png"
                jpg_rel = f"documents/{logical_id}/{logical_id}.jpg"
                xml_rel = f"documents/{logical_id}/{logical_id}.xml"

                render_extended_pdf(document, path_of(pdf_rel))
                with pymupdf.open(files / pdf_rel) as rendered:
                    if rendered.page_count < 1:
                        raise RuntimeError(f"Generated PDF has no pages: {pdf_rel}")
                    pixmap = rendered[0].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
                    pixmap.save(path_of(png_rel))
                    pixmap.save(path_of(jpg_rel))
                path_of(xml_rel).write_bytes(extended_xml(canonical))

                for rel, layout in (
                    (pdf_rel, "PDF"), (png_rel, "PNG"),
                    (jpg_rel, "JPG"), (xml_rel, "XML"),
                ):
                    record(
                        rel,
                        "selected_core",
                        "extract",
                        direction=direction,
                        layout=layout,
                        ground_truth=selected_ground_truth,
                        expected_document_type_override=type_key,
                    )

    if include_vat_baseline:
        # Controlled business-invalid examples retain the original values as Ground Truth.
        # The rendered input contains exactly the named mutation.
        invalid_kinds = (
            "invalid_tax_code",
            "invalid_vat_rate",
            "missing_buyer_name",
            "negative_qty",
        )
        for direction in ("incoming", "outgoing"):
            for error_kind in invalid_kinds:
                current_seed = next(next_seed)
                original = invoice_for(company, direction, current_seed)
                expected_values = truth(original)
                mutated = mutate_invoice(
                    original,
                    seed=current_seed + 1,
                    error_kind=error_kind,
                )
                scenario_id = f"invalid-{error_kind}-{direction}-{current_seed}"

                pdf_rel = f"business-invalid/{error_kind}-{direction}.pdf"
                export_pdf(mutated, path_of(pdf_rel))
                record(
                    pdf_rel,
                    f"business_invalid_{error_kind}",
                    "needs_review",
                    mutated,
                    direction,
                    "A",
                    ground_truth=expected_values,
                    expected_error=error_kind,
                    scenario_id=scenario_id,
                )

                if error_kind == "invalid_tax_code":
                    xml_rel = f"business-invalid/{error_kind}-{direction}.xml"
                    path_of(xml_rel).write_bytes(hdon_xml(mutated))
                    record(
                        xml_rel,
                        f"business_invalid_{error_kind}",
                        "needs_review",
                        mutated,
                        direction,
                        "tct-hdon-v1",
                        ground_truth=expected_values,
                        expected_error=error_kind,
                        scenario_id=scenario_id,
                        available_fields=XML_EXTRACTABLE_FIELDS,
                    )

        # Cặp XML + PDF của cùng một hóa đơn (ING 06)
        inv = invoice_for(company, "incoming", next(next_seed))
        path_of("pair/pair.xml").write_bytes(hdon_xml(inv))
        export_pdf(inv, path_of("pair/pair.pdf"))
        record(
            "pair/pair.xml", "related_pair", "one_canonical_record", inv, "incoming",
            scenario_id="PAIR-001",
            available_fields=XML_EXTRACTABLE_FIELDS,
        )
        record(
            "pair/pair.pdf", "related_pair", "one_canonical_record", inv, "incoming",
            scenario_id="PAIR-001",
        )

        source_invoice_xml = "documents/vat-incoming-001/vat-incoming-001.xml"
        shutil.copy(files / source_invoice_xml, path_of("duplicate/same-bytes.xml"))
        record(
            "duplicate/same-bytes.xml",
            "duplicate",
            "duplicate",
            inv=invoice_for(company, "incoming", seed * 1000),
            duplicate_of=source_invoice_xml,
            scenario_id="DUPLICATE-001",
            available_fields=XML_EXTRACTABLE_FIELDS,
        )

        other = dict(company, tax_code=OTHER_TAX_IDS[0], legal_name="CÔNG TY KHÁC (GIẢ LẬP)")
        inv = invoice_for(other, "incoming", next(next_seed))
        inv.seller.tax_code = OTHER_TAX_IDS[1]
        path_of("entity/wrong-entity.xml").write_bytes(hdon_xml(inv))
        record(
            "entity/wrong-entity.xml", "wrong_entity", "reject_or_flag", inv,
            expected_error="entity_mismatch",
            scenario_id="ENTITY-MISMATCH-001",
            available_fields=XML_EXTRACTABLE_FIELDS,
        )

    for doc_layout in ("A", "B"):
        for i in range(count):
            rel = f"receipt/{doc_layout}-{i + 1:03d}.pdf"
            receipt(path_of(rel), doc_layout, company, next(next_seed), "Đã tiếp nhận" if i % 2 == 0 else "Đã chấp nhận")
            record(rel, "submission_receipt", "classify", layout=doc_layout)
    if selected_types is None:
        for i in range(count):
            rel = f"notice/{i + 1:03d}.pdf"
            notice = create_extended_document("tax_notice", seed=next(next_seed))
            notice.recipient_name, notice.recipient_tax_code = company["legal_name"], company["tax_code"]
            render_extended_pdf(notice, path_of(rel))
            record(rel, "tax_notice", "classify", layout="A")

    mixed_source_row = next(
        (row for row in rows if row.get("expected") == "extract" and Path(row["file"]).suffix.lower() == ".pdf"),
        None,
    )
    if mixed_source_row is None:
        raise RuntimeError("Selected document types did not produce a PDF for mixed acceptance fixture")
    mixed_source_path = files / mixed_source_row["file"]

    for i in range(20):
        rel = f"unknown/{i + 1:03d}.pdf"
        text_pdf(path_of(rel), ["THỰC ĐƠN TIỆC CUỐI NĂM" if i % 2 else "BIÊN BẢN HỌP NỘI BỘ", f"Bản số {i + 1}"])
        record(rel, "unknown", "needs_review")
        rel = f"mixed/{i + 1:03d}.pdf"
        with pymupdf.open(mixed_source_path) as merged, \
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
    # Build the size-boundary fixture independently of the selected document types.
    # Non-VAT selections still need the shared upload-safety acceptance corpus.
    with pymupdf.open() as boundary_doc:
        boundary_doc.new_page()
        source_bytes = boundary_doc.tobytes()
    size_limit = 20 * 1024 * 1024
    if len(source_bytes) >= size_limit:
        raise RuntimeError("Minimal boundary PDF is unexpectedly larger than 20 MiB")
    exact_size_pdf = source_bytes + (b" " * (size_limit - len(source_bytes)))

    if include_vat_baseline:
        # Exercise exact input limits and just-over-limit cases with valid invoice content.
        boundary_invoice = invoice_for(company, "incoming", next(next_seed))
        with tempfile.TemporaryDirectory() as boundary_tmp:
            boundary_source = Path(boundary_tmp) / "boundary-source.pdf"
            export_pdf(boundary_invoice, boundary_source)
            path_of("boundary/size-20MiB.pdf").write_bytes(exact_size_pdf)
            record(
                "boundary/size-20MiB.pdf",
                "boundary_valid",
                "extract",
                boundary_invoice,
                "incoming",
                "A-20MiB",
            )

            with pymupdf.open(boundary_source) as source, pymupdf.open() as thirty_pages:
                for _ in range(30):
                    thirty_pages.insert_pdf(source, from_page=0, to_page=0)
                thirty_pages.save(path_of("boundary/pages-30.pdf"))
            record(
                "boundary/pages-30.pdf",
                "boundary_valid",
                "extract",
                boundary_invoice,
                "incoming",
                "A-30-pages",
            )

    path_of("unsafe/over-20MiB.pdf").write_bytes(exact_size_pdf + b" ")
    for path in sorted((files / "unsafe").iterdir()):
        # Match the current THTAX upload/safety verdict codes.
        unsafe_error_codes = {
            "xxe.xml": "unsafe_xml",
            "malformed.xml": "corrupt_file",
            "empty.pdf": "empty_file",
            "fake.pdf": "corrupt_file",
            "password.pdf": "password_protected",
            "31-pages.pdf": "too_many_pages",
            "over-20MiB.pdf": "file_too_large",
        }
        record(
            f"unsafe/{path.name}",
            "unsafe",
            "reject_or_quarantine",
            expected_error=unsafe_error_codes.get(path.name, "invalid_input"),
            scenario_id=f"UNSAFE-{path.stem}",
        )

    with open(out / "expected.csv", "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    hashes = {row["file"]: hashlib.sha256((files / row["file"]).read_bytes()).hexdigest() for row in rows}
    expected_csv_sha256 = hashlib.sha256((out / "expected.csv").read_bytes()).hexdigest()
    xml_profiles = {}
    if include_vat_baseline:
        xml_profiles["vat_invoice"] = "tct-hdon-v1"
    for type_key in (selected_types or []):
        if type_key != "vat_invoice":
            xml_profiles[type_key] = "synthetic-tax-document-v1"
    manifest_contract = {
        "extensions": ["pdf", "jpg", "jpeg", "png", "xml"],
        "max_file_bytes": 20 * 1024 * 1024,
        "max_pdf_pages": 30,
        "xml_mapping_version": (
            "tct-hdon-v1"
            if set(xml_profiles.values()) <= {"tct-hdon-v1"}
            else "synthetic-tax-document-v1"
            if set(xml_profiles.values()) <= {"synthetic-tax-document-v1"}
            else "multi-profile-internal-v1"
        ),
        **(
            {"xml_profiles": xml_profiles}
            if set(xml_profiles.values()) - {"tct-hdon-v1"}
            else {}
        ),
        "xml_schema_legally_verified": False,
    }
    (out / "manifest.json").write_text(json.dumps(
        {
            "dataset_id": name,
            "dataset_profile": "THTAX_ACCEPTANCE",
            "profile_version": "1.0",
            "generator_version": "0.1.0",
            "company_tax_code": company["tax_code"],
            "seed": seed,
            "count_per_group": count,
            "selected_document_types": selected_types if selected_types is not None else ["vat_invoice"],
            "selected_document_count_per_type_and_direction": count,
            "synthetic": True,
            "input_contract": manifest_contract,
            "sample_count": len(rows),
            "case_counts": dict(Counter(row["case"] for row in rows)),
            "expected_file": {
                "path": "expected.csv",
                "encoding": "utf-8-sig",
                "sha256": expected_csv_sha256,
            },
            "files": hashes,
        },
        ensure_ascii=False,
        indent=2,
    ), encoding="utf-8")

    upload_archive = out.parent / f"{name}-upload.zip"
    sample_id_by_source = {row["file"]: row["sample_id"] for row in rows}
    document_id_by_source = _document_id_map(rows, seed=seed)
    upload_path_by_source = {
        row["file"]: _upload_input_path(row, document_id_by_source[row["file"]])
        for row in rows
    }
    upload_manifest = {
        "schema_version": "1.0",
        "dataset_id": name,
        "profile": "THTAX_ACCEPTANCE",
        "profile_version": "1.0",
        "generator_version": "0.1.0",
        "synthetic": True,
        "input_contract": {
            key: value
            for key, value in manifest_contract.items()
            if key in {"extensions", "max_file_bytes", "max_pdf_pages"}
        },
        "samples": [
            {
                "sample_id": row["sample_id"],
                "document_id": document_id_by_source[row["file"]],
                "input_path": upload_path_by_source[row["file"]],
                "sha256": hashes[row["file"]],
                "bytes": (files / row["file"]).stat().st_size,
                **({"scenario_id": row["scenario_id"]} if row.get("case") == "related_pair" else {}),
                **({
                    "duplicate_of_sample_id": sample_id_by_source[row["duplicate_of"]]
                } if row.get("duplicate_of") else {}),
            }
            for row in rows
        ],
    }
    scenario_groups: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        scenario_id = row.get("scenario_id", "")
        if row.get("case") == "related_pair" and scenario_id:
            scenario_groups.setdefault(scenario_id, []).append({
                "sample_id": row["sample_id"],
                "input_path": upload_path_by_source[row["file"]],
            })
    upload_manifest["related_groups"] = [
        {"scenario_id": scenario_id, "artifacts": artifacts}
        for scenario_id, artifacts in sorted(scenario_groups.items())
    ]
    with zipfile.ZipFile(upload_archive, "w", zipfile.ZIP_DEFLATED) as archive:
        for row in rows:
            archive.write(files / row["file"], upload_path_by_source[row["file"]])
        archive.writestr(
            "manifest.json",
            json.dumps(upload_manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8"),
        )

    report = validate_pack(out, upload_archive=upload_archive)
    (out / "validation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if report["status"] != "passed":
        raise RuntimeError("THTAX acceptance dataset failed integrity validation")

    _write_full_dataset_archive(out, rows, document_id_by_source, hashes, report)
    return out


def validate_pack(pack_dir: Path, upload_archive: Path | None = None) -> dict:
    """Validate sample coverage, Ground Truth structure, hashes and clean upload isolation."""
    pack_dir = Path(pack_dir)
    checks: list[dict] = []

    def add(name: str, passed: bool, details: str) -> None:
        checks.append({
            "check": name,
            "status": "passed" if passed else "failed",
            "details": details,
        })

    try:
        manifest = json.loads((pack_dir / "manifest.json").read_text(encoding="utf-8"))
        with (pack_dir / "expected.csv").open("r", newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, json.JSONDecodeError, csv.Error) as exc:
        return {
            "status": "failed",
            "sample_count": 0,
            "checks": [{"check": "load_metadata", "status": "failed", "details": str(exc)}],
        }

    file_paths = [row.get("file", "") for row in rows]
    sample_ids = [row.get("sample_id", "") for row in rows]
    root = (pack_dir / "files").resolve()
    safe_file_paths: dict[str, Path] = {}
    unsafe_paths = []
    for rel in file_paths:
        posix_path = PurePosixPath(rel.replace("\\", "/"))
        windows_path = PureWindowsPath(rel)
        candidate = (root / Path(*posix_path.parts)).resolve()
        is_safe = (
            bool(rel)
            and not posix_path.is_absolute()
            and not windows_path.is_absolute()
            and not windows_path.drive
            and ".." not in posix_path.parts
            and candidate.is_relative_to(root)
        )
        if is_safe:
            safe_file_paths[rel] = candidate
        else:
            unsafe_paths.append(rel)
    add(
        "safe_relative_paths",
        not unsafe_paths,
        f"Unsafe paths: {unsafe_paths[:10]}",
    )
    add("unique_sample_ids", len(sample_ids) == len(set(sample_ids)) and all(sample_ids),
        f"{len(sample_ids)} rows; {len(set(sample_ids))} unique IDs.")
    add("unique_sample_paths", len(file_paths) == len(set(file_paths)) and all(file_paths),
        f"{len(file_paths)} rows; {len(set(file_paths))} unique paths.")

    manifest_files = manifest.get("files", {})
    add("manifest_coverage", set(file_paths) == set(manifest_files),
        f"CSV rows={len(file_paths)}; manifest files={len(manifest_files)}.")

    missing = [
        rel for rel, sample_path in safe_file_paths.items()
        if not sample_path.is_file()
    ]
    add("all_files_exist", not missing and not unsafe_paths, f"Missing files: {missing[:10]}")

    hash_mismatches = []
    actual_hashes: dict[str, str] = {}
    for rel, sample_path in safe_file_paths.items():
        if sample_path.is_file():
            actual = hashlib.sha256(sample_path.read_bytes()).hexdigest()
            actual_hashes[rel] = actual
            if manifest_files.get(rel) != actual:
                hash_mismatches.append(rel)
    add(
        "sha256_integrity",
        not hash_mismatches and not unsafe_paths,
        f"Hash mismatches: {hash_mismatches[:10]}",
    )

    invalid_gt = []
    missing_critical = []
    invalid_duplicate_links = []
    duplicate_hash_mismatches = []
    for row in rows:
        try:
            expected_values = json.loads(row.get("ground_truth_json") or "{}")
            json.loads(row.get("observed_values_json") or "{}")
            json.loads(row.get("intentional_errors_json") or "{}")
        except json.JSONDecodeError:
            invalid_gt.append(row.get("file", ""))
            continue
        if row.get("expected") == "extract":
            required = (
                "invoice_series", "invoice_number", "issue_date",
                "seller_tax_id", "gross_total",
            )
            missing_fields = [key for key in required if not expected_values.get(key)]
            if missing_fields:
                missing_critical.append({"file": row.get("file"), "fields": missing_fields})
        duplicate_of = row.get("duplicate_of", "")
        sample_path = row.get("file", "")
        if duplicate_of:
            if duplicate_of not in file_paths:
                invalid_duplicate_links.append(sample_path)
            elif (
                sample_path in manifest_files
                and duplicate_of in manifest_files
                and manifest_files[sample_path] != manifest_files[duplicate_of]
            ):
                duplicate_hash_mismatches.append(sample_path)
    add("ground_truth_json_valid", not invalid_gt, f"Invalid Ground Truth rows: {invalid_gt[:10]}")
    expected_file = manifest.get("expected_file", {})
    expected_hash = expected_file.get("sha256")
    actual_expected_hash = hashlib.sha256((pack_dir / "expected.csv").read_bytes()).hexdigest()
    add("expected_csv_integrity", expected_hash == actual_expected_hash,
        "expected.csv checksum matches manifest." if expected_hash == actual_expected_hash
        else "expected.csv checksum does not match manifest.")
    add("critical_field_ground_truth", not missing_critical,
        f"Rows missing critical expected values: {missing_critical[:10]}")
    add("duplicate_references_resolve", not invalid_duplicate_links,
        f"Unresolved duplicate references: {invalid_duplicate_links[:10]}")
    add("duplicate_content_matches_source", not duplicate_hash_mismatches,
        f"Duplicate files with different hashes: {duplicate_hash_mismatches[:10]}")
    pair_rows = [row for row in rows if row.get("scenario_id") == "PAIR-001"]
    vat_selected = "vat_invoice" in manifest.get("selected_document_types", ["vat_invoice"])
    expected_pair_rows = 2 if vat_selected else 0
    add("related_pair_coverage", len(pair_rows) == expected_pair_rows,
        f"PAIR-001 contains {len(pair_rows)} artifacts; expected {expected_pair_rows}.")

    if upload_archive is None:
        upload_archive = pack_dir.parent / f"{pack_dir.name}-upload.zip"
    upload_errors = []
    document_ids = _document_id_map(rows, seed=manifest.get("seed", 42))
    try:
        with zipfile.ZipFile(upload_archive) as archive:
            upload_names = archive.namelist()
            expected_upload_paths = {
                _upload_input_path(row, document_ids[row["file"]]): row["file"]
                for row in rows
            }
            expected_names = set(expected_upload_paths) | {"manifest.json"}
            if len(upload_names) != len(set(upload_names)):
                upload_errors.append("duplicate archive paths")
            if set(upload_names) != expected_names:
                upload_errors.append("archive contents differ from neutral sample index and safe manifest")
            forbidden = {
                "expected.csv", "validation_report.json",
                "canonical.json", "ground_truth.json",
            }
            leaked = sorted(name for name in upload_names if Path(name).name in forbidden)
            if leaked:
                upload_errors.append(f"label leakage: {leaked}")
            try:
                upload_manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
                sample_rows = upload_manifest.get("samples", [])
                safe_keys = {
                    "schema_version", "dataset_id", "profile", "profile_version",
                    "generator_version", "synthetic", "input_contract", "samples",
                    "related_groups",
                }
                sample_map = {
                    item.get("input_path"): item.get("sha256")
                    for item in sample_rows
                }
                expected_hashes = {
                    input_path: manifest_files.get(source_path)
                    for input_path, source_path in expected_upload_paths.items()
                }
                sample_ids = {item.get("sample_id") for item in sample_rows}
                identity_ok = all(
                    isinstance(item.get("document_id"), str)
                    and item["document_id"]
                    and len(PurePosixPath(item.get("input_path", "")).parts) == 3
                    and PurePosixPath(item["input_path"]).parts[0] == "inputs"
                    and PurePosixPath(item["input_path"]).parts[1] in {
                        item["document_id"], "Invalid", "unknown_documents"
                    }
                    and item["input_path"] in expected_upload_paths
                    and (
                        re.fullmatch(r"duplicated_\d{3}", item["document_id"]) is not None
                        or re.fullmatch(r"mixed\d{3}", item["document_id"]) is not None
                        or re.fullmatch(
                            r"(?:tax_invoice|sales_invoice|adjustment_invoice|replacement_invoice|pit_withholding|fee_receipt|state_budget_payment|tax_notice|submission_receipt|unknown_document|invalid_input|document)\d{3}",
                            item["document_id"],
                        ) is not None
                    )
                    and PurePosixPath(item["input_path"]).stem in {
                        item["document_id"],
                        f"{item['document_id']}_scan",
                        f"{item['document_id']}-layout-b",
                    }
                    for item in sample_rows
                )
                if not identity_ok:
                    upload_errors.append("document IDs and input folder names are not semantic or do not match")
                relation_targets = [
                    item.get("duplicate_of_sample_id")
                    for item in sample_rows
                    if item.get("duplicate_of_sample_id")
                ]
                paths_ok = (
                    set(sample_map) == set(expected_upload_paths)
                    and all(sample_map[path] == expected_hashes[path] for path in expected_upload_paths)
                    and all(target in sample_ids for target in relation_targets)
                    and all(
                        hashlib.sha256(archive.read(input_path)).hexdigest() == expected_hashes[input_path]
                        for input_path in expected_upload_paths
                    )
                )
                no_labels = (
                    set(upload_manifest) == safe_keys
                    and not any(
                        token in json.dumps(upload_manifest, ensure_ascii=False).casefold()
                        for token in ("expected_triage", "expected_error", "ground_truth", "observed_values", "intentional_errors", "business-invalid", "unsafe/")
                    )
                    and all("case" not in item and "expected" not in item for item in sample_rows)
                )
                if not paths_ok:
                    upload_errors.append("safe manifest sample paths, hashes or relationships are incomplete")
                if not no_labels:
                    upload_errors.append("safe manifest contains unexpected fields or answer labels")
            except (KeyError, AttributeError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
                upload_errors.append("safe upload manifest is missing or malformed")
    except (OSError, zipfile.BadZipFile) as exc:
        upload_errors.append(str(exc))
    add("clean_upload_archive", not upload_errors,
        "; ".join(upload_errors) or "Only indexed input files are present.")

    return {
        "status": "passed" if all(check["status"] == "passed" for check in checks) else "failed",
        "sample_count": len(rows),
        "case_counts": dict(Counter(row.get("case", "") for row in rows)),
        "checks_passed": sum(check["status"] == "passed" for check in checks),
        "checks_failed": sum(check["status"] == "failed" for check in checks),
        "checks": checks,
    }
