"""Dataset quality, scenario packaging and reproducibility helpers.

The module validates synthetic dataset integrity. It does not certify legal
validity of unverified document schemas or XML interchange formats.
"""
from __future__ import annotations

import csv
import hashlib
import json
import mimetypes
import random
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

from .bundle_tools import _refresh_manifest
from .exporters import write_bundle
from .extended_docs import create_extended_document, write_extended_bundle
from .factory import CATALOG, create_sample_invoice
from .model import InvoiceLine, Party, round_amount
from .validation import validate_invoice
from .extended_validation import validate_extended_document


INPUT_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".xml"}
FORBIDDEN_UPLOAD_NAMES = {
    "canonical.json",
    "ground_truth.json",
    "expected.csv",
    "batch_manifest.json",
    "validation_report.json",
    "dataset_index.json",
    "dataset_index.csv",
    "relationship.json",
    "pages.json",
    "adjusted_state.json",
}


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def expand_invoice_for_multi_page(invoice: Any, seed: int, target_lines: int = 42) -> None:
    """Add distinct synthetic line items so the rendered invoice spans pages."""
    rng = random.Random(seed ^ 0x5A17C3)
    vat_rate = invoice.lines[0].vat_rate if invoice.lines else 0
    while len(invoice.lines) < target_lines:
        index = len(invoice.lines) + 1
        name, unit, min_price, max_price = rng.choice(CATALOG)
        quantity = invoice.lines[0].quantity if invoice.lines else 1
        quantity = quantity.__class__(str(rng.randint(1, 5)))
        price = quantity.__class__(str(rng.randrange(min_price, max_price, 100_000)))
        invoice.lines.append(
            InvoiceLine(
                name=f"{name} - Hạng mục {index:02d}",
                unit=unit,
                quantity=quantity,
                unit_price=price,
                vat_rate=vat_rate,
            )
        )
    invoice.extra["scenario"] = "multi_page"
    invoice.extra["expected_page_content"] = "distinct_sequential_line_items"


def add_page_assets(document_dir: Path, base_name: str, canonical: dict[str, Any]) -> dict[str, Any]:
    """Render every PDF page to its own PNG/JPG and record page-to-content mapping."""
    pdf_candidates = [
        path for path in document_dir.glob("*.pdf")
        if not path.name.endswith("_scan.pdf")
    ]
    if not pdf_candidates:
        return {"page_count": 0, "pages": []}
    primary_pdf = next(
        (p for p in pdf_candidates if p.name == f"{base_name}.pdf"),
        sorted(pdf_candidates)[0],
    )
    image_dir = document_dir / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    line_items = canonical.get("lines", canonical.get("items", [])) or []
    line_names = [
        str(item.get("name", ""))
        for item in line_items
        if isinstance(item, dict) and item.get("name")
    ]
    pages: list[dict[str, Any]] = []
    raster_pages: list[Image.Image] = []

    with pymupdf.open(primary_pdf) as pdf:
        for page_index, page in enumerate(pdf, start=1):
            pixmap = page.get_pixmap(dpi=160, alpha=False)
            png_path = image_dir / f"{base_name}_page_{page_index:02d}.png"
            jpg_path = image_dir / f"{base_name}_page_{page_index:02d}.jpg"
            pixmap.save(png_path)
            image = Image.open(png_path).convert("RGB")
            image.save(jpg_path, format="JPEG", quality=92)
            raster_pages.append(image)
            page_text = page.get_text("text")
            page_items = [
                {"line_index": idx, "description": name}
                for idx, name in enumerate(line_names, start=1)
                if name in page_text
            ]
            pages.append({
                "page_number": page_index,
                "artifacts": [
                    png_path.relative_to(document_dir).as_posix(),
                    jpg_path.relative_to(document_dir).as_posix(),
                ],
                "line_items": page_items,
            })

    if canonical.get("extra", {}).get("scenario") == "multi_page" and len(pages) < 2:
        raise ValueError(
            f"Multi-page sample did not paginate: {canonical.get('document_id')}"
        )
    page_numbers = [item["page_number"] for item in pages]
    if page_numbers != list(range(1, len(pages) + 1)):
        raise ValueError("Page assets do not map to sequential PDF pages")

    scan_path = document_dir / f"{base_name}_scan.pdf"
    if raster_pages:
        first, *rest = raster_pages
        first.save(
            scan_path,
            format="PDF",
            resolution=150.0,
            save_all=True,
            append_images=rest,
        )

    page_data = {
        "document_id": canonical.get("document_id"),
        "page_count": len(pages),
        "is_multi_page": len(pages) > 1,
        "pages": pages,
    }
    _write_json(document_dir / "pages.json", page_data)

    gt_path = document_dir / "ground_truth.json"
    if gt_path.is_file():
        gt = json.loads(gt_path.read_text(encoding="utf-8"))
        gt["pages"] = page_data
        _write_json(gt_path, gt)

    _refresh_manifest(document_dir)
    manifest_path = document_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["page_count"] = len(pages)
    manifest["is_multi_page"] = len(pages) > 1
    manifest["primary_input_artifact"] = primary_pdf.name
    manifest["page_mapping_artifact"] = "pages.json"
    _write_json(manifest_path, manifest)
    return page_data


def _apply_company_to_mixed(doc: Any, company: dict[str, Any], direction: str) -> None:
    party = Party(
        name=company["legal_name"],
        address=company.get("address", ""),
        tax_code=company["tax_code"],
    )
    if hasattr(doc, "seller") and hasattr(doc, "buyer"):
        if direction == "incoming":
            doc.buyer = party
        else:
            doc.seller = party
        return

    # The test company is the recipient for sales and fee-receipt samples.
    if doc.document_type == "sales_invoice":
        role = "recipient" if direction == "incoming" else "issuer"
    elif doc.document_type in {"fee_receipt", "state_budget_payment", "tax_notice"}:
        role = "recipient"
    elif doc.document_type == "pit_withholding":
        role = "issuer"
    else:
        role = "recipient"
    setattr(doc, f"{role}_name", company["legal_name"])
    setattr(doc, f"{role}_tax_code", company["tax_code"])
    setattr(doc, f"{role}_address", company.get("address", ""))


def _next_sequential_folder_code(root: Path, prefix: str) -> int:
    """Return the next three-digit sequential ID for mixed/duplicate fixtures."""
    root.mkdir(parents=True, exist_ok=True)
    pattern = re.compile(rf"^{re.escape(prefix)}(\d{{3}})$")
    used = [
        int(match.group(1))
        for child in root.iterdir()
        if child.is_dir() and (match := pattern.fullmatch(child.name))
    ]
    next_code = max(used, default=0) + 1
    if next_code > 999:
        raise ValueError(f"No three-digit IDs remain for {prefix} fixtures")
    return next_code


def build_mixed_sample(
    batch_dir: Path,
    company: dict[str, Any],
    seed: int,
    direction: str,
    code: int,
) -> dict[str, Any]:
    """Create a new mixed PDF whose embedded logical documents are unique to it."""
    mixed_root = batch_dir / "mixed"
    code = _next_sequential_folder_code(mixed_root, "mixed")
    sample_dir = mixed_root / f"mixed{code:03d}"
    staging = sample_dir / ".staging"
    staging.mkdir(parents=True, exist_ok=False)
    components: list[dict[str, Any]] = []
    merged = pymupdf.open()
    component_types = ("vat_invoice", "sales_invoice", "fee_receipt")

    try:
        for index, type_key in enumerate(component_types):
            component_seed = seed + 700_000_000 + index * 10_007
            if type_key == "vat_invoice":
                doc = create_sample_invoice(component_seed, scenario="valid")
                _apply_company_to_mixed(doc, company, direction)
                errors = validate_invoice(doc)
                if errors:
                    raise ValueError("Mixed VAT component failed validation: " + "; ".join(errors))
                component_dir = staging / f"component-{index + 1:02d}"
                write_bundle(doc, component_dir)
                source_pdf = component_dir / "invoice.pdf"
                canonical = doc.to_dict()
                gt = json.loads((component_dir / "ground_truth.json").read_text(encoding="utf-8"))
            else:
                doc = create_extended_document(type_key, seed=component_seed)
                _apply_company_to_mixed(doc, company, direction)
                errors = validate_extended_document(doc)
                if errors:
                    raise ValueError(
                        f"Mixed {type_key} component failed validation: " + "; ".join(errors)
                    )
                component_dir = staging / f"component-{index + 1:02d}"
                write_extended_bundle(doc, component_dir, seed=component_seed)
                source_pdf = component_dir / "document.pdf"
                canonical = doc.to_dict()
                gt = json.loads((component_dir / "ground_truth.json").read_text(encoding="utf-8"))

            start_page = len(merged) + 1
            with pymupdf.open(source_pdf) as source:
                merged.insert_pdf(source)
            end_page = len(merged)
            components.append({
                "document_id": canonical["document_id"],
                "document_type": type_key,
                "page_start": start_page,
                "page_end": end_page,
                "canonical": canonical,
                "ground_truth": gt,
            })

        sample_dir.mkdir(parents=True, exist_ok=True)
        output_pdf = sample_dir / f"mixed{code:03d}.pdf"
        merged.save(output_pdf, garbage=4, deflate=True)
    finally:
        merged.close()
        shutil.rmtree(staging, ignore_errors=True)

    public_components = []
    for component in components:
        doc_id = component["document_id"]
        gt = component.pop("ground_truth")
        canonical = component.pop("canonical")
        public_components.append(component)
        _write_json(batch_dir / "ground_truth" / "mixed_documents" / f"{doc_id}.json", {
            "document_id": doc_id,
            "document_type": component["document_type"],
            "canonical": canonical,
            "ground_truth": gt,
        })

    with pymupdf.open(output_pdf) as merged_pdf:
        page_count = merged_pdf.page_count
    manifest = {
        "sample_id": f"MIXED-{code:03d}",
        "file": output_pdf.name,
        "sha256": sha256_file(output_pdf),
        "bytes": output_pdf.stat().st_size,
        "page_count": page_count,
        "components": public_components,
        "expected_outcome": "multiple_logical_documents_in_one_input",
        "synthetic": True,
    }
    _write_json(sample_dir / "manifest.json", manifest)
    return manifest


def build_duplicate_sample(batch_dir: Path, code: int = 1) -> dict[str, Any] | None:
    """Create an explicit duplicate artifact linked to an existing logical document."""
    documents_root = batch_dir / "documents"
    candidates = []
    for canonical_path in documents_root.rglob("canonical.json"):
        document_dir = canonical_path.parent
        if "negative" in document_dir.parts:
            continue
        try:
            canonical = json.loads(canonical_path.read_text(encoding="utf-8"))
            manifest = json.loads((document_dir / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if manifest.get("validation_status") not in {"valid_synthetic", "reference_unverified_synthetic", "core_synthetic_passed"}:
            continue
        pdfs = [
            path for path in document_dir.glob("*.pdf")
            if not path.name.endswith("_scan.pdf")
        ]
        if pdfs:
            candidates.append((canonical, document_dir, sorted(pdfs)[0]))

    if not candidates:
        return None

    canonical, source_dir, source_file = sorted(candidates, key=lambda item: item[0]["document_id"])[0]
    duplicate_root = batch_dir / "duplicate"
    code = _next_sequential_folder_code(duplicate_root, "DUP-")
    sample_dir = duplicate_root / f"DUP-{code:03d}"
    sample_dir.mkdir(parents=True, exist_ok=False)
    duplicate_path = sample_dir / f"DUP-{code:03d}{source_file.suffix.lower()}"
    shutil.copy2(source_file, duplicate_path)
    digest = sha256_file(duplicate_path)
    source_relative = source_file.relative_to(batch_dir).as_posix()
    relationship = {
        "sample_id": f"DUP-{code:03d}",
        "duplicate_of_document_id": canonical["document_id"],
        "source_artifact": source_relative,
        "duplicate_artifact": duplicate_path.relative_to(batch_dir).as_posix(),
        "duplicate_mode": "byte_identical",
        "sha256": digest,
        "expected_outcome": "duplicate",
        "expected_triage": "DUPLICATE",
    }
    _write_json(sample_dir / "relationship.json", relationship)
    return relationship


def write_ground_truth_catalogs(batch_dir: Path, mixed_manifest: dict[str, Any] | None = None) -> dict[str, int]:
    """Create searchable, normalized Ground Truth catalogs at dataset root."""
    root = batch_dir / "ground_truth"
    root.mkdir(parents=True, exist_ok=True)
    documents, fields, classifications, validations, relationships, pages = [], [], [], [], [], []
    duplicates: list[dict[str, Any]] = []

    for gt_path in sorted((batch_dir / "documents").rglob("ground_truth.json")):
        try:
            gt = json.loads(gt_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        manifest_path = gt_path.parent / "manifest.json"
        manifest = {}
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        doc_id = gt.get("document_id") or manifest.get("document_id")
        doc_type = gt.get("document_type") or manifest.get("document_type")
        documents.append({
            "document_id": doc_id,
            "document_type": doc_type,
            "document_label": gt.get("document_label") or manifest.get("validation_status"),
            "source_path": gt_path.parent.relative_to(batch_dir).as_posix(),
        })
        classifications.append({
            "document_id": doc_id,
            "expected_document_type": doc_type,
            "document_label": gt.get("document_label"),
        })
        for field_name, expected in (gt.get("fields") or {}).items():
            fields.append({
                "document_id": doc_id,
                "field": field_name,
                "expected": expected,
            })
        validations.append({
            "document_id": doc_id,
            "expected_errors": gt.get("expected_validation_errors", []),
            "expected_error_code": gt.get("expected_error_code"),
            "document_label": gt.get("document_label"),
        })
        relation = gt.get("relationships") or {}
        if isinstance(relation, dict):
            if relation:
                relationships.append({"document_id": doc_id, **relation})
        elif isinstance(relation, list):
            for relation_item in relation:
                if isinstance(relation_item, dict):
                    relationships.append({"document_id": doc_id, **relation_item})
                elif relation_item not in (None, ""):
                    relationships.append({
                        "document_id": doc_id,
                        "relationship_description": str(relation_item),
                    })
        elif relation not in (None, ""):
            relationships.append({
                "document_id": doc_id,
                "relationship_description": str(relation),
            })
        page_data = gt.get("pages")
        if page_data:
            pages.append(page_data)

    mixed_documents = []
    if mixed_manifest:
        mixed_documents = [
            {
                "document_id": item["document_id"],
                "document_type": item["document_type"],
                "sample_id": mixed_manifest["sample_id"],
                "page_start": item["page_start"],
                "page_end": item["page_end"],
            }
            for item in mixed_manifest.get("components", [])
        ]
        for item in mixed_documents:
            mixed_gt_path = root / "mixed_documents" / f"{item['document_id']}.json"
            if not mixed_gt_path.is_file():
                continue
            try:
                mixed_gt_record = json.loads(mixed_gt_path.read_text(encoding="utf-8"))
                mixed_gt = mixed_gt_record.get("ground_truth") or {}
            except (OSError, json.JSONDecodeError):
                continue
            classifications.append({
                "document_id": item["document_id"],
                "expected_document_type": item["document_type"],
                "document_label": mixed_gt.get("document_label"),
                "sample_id": item["sample_id"],
                "page_start": item["page_start"],
                "page_end": item["page_end"],
            })
            for field_name, expected in (mixed_gt.get("fields") or {}).items():
                fields.append({
                    "document_id": item["document_id"],
                    "field": field_name,
                    "expected": expected,
                    "sample_id": item["sample_id"],
                    "page_start": item["page_start"],
                    "page_end": item["page_end"],
                })
            relation = mixed_gt.get("relationships") or {}
            if isinstance(relation, dict):
                if relation:
                    relationships.append({"document_id": item["document_id"], **relation})
            elif isinstance(relation, list):
                for relation_item in relation:
                    if isinstance(relation_item, dict):
                        relationships.append({
                            "document_id": item["document_id"],
                            **relation_item,
                        })
                    elif relation_item not in (None, ""):
                        relationships.append({
                            "document_id": item["document_id"],
                            "relationship_description": str(relation_item),
                        })
            elif relation not in (None, ""):
                relationships.append({
                    "document_id": item["document_id"],
                    "relationship_description": str(relation),
                })
            validations.append({
                "document_id": item["document_id"],
                "expected_errors": mixed_gt.get("expected_validation_errors", []),
                "expected_error_code": mixed_gt.get("expected_error_code"),
                "document_label": mixed_gt.get("document_label"),
                "sample_id": item["sample_id"],
            })
    _write_json(root / "documents.json", documents + mixed_documents)
    _write_json(root / "fields.json", fields)
    _write_json(root / "classification.json", classifications)
    _write_json(root / "validation.json", validations)
    _write_json(root / "relationships.json", relationships)
    _write_json(root / "pages.json", pages)
    _write_json(root / "mixed_documents.json", mixed_documents)

    index_rows = []
    for document in documents:
        index_rows.append({
            "sample_kind": "document",
            "sample_id": document["document_id"],
            "document_id": document["document_id"],
            "document_type": document["document_type"],
            "relative_path": document["source_path"],
            "expected_outcome": document["document_label"],
        })
    if mixed_manifest:
        index_rows.append({
            "sample_kind": "mixed",
            "sample_id": mixed_manifest["sample_id"],
            "document_id": "",
            "document_type": "mixed",
            "relative_path": f'mixed/{mixed_manifest["sample_id"].lower().replace("-", "")}',
            "expected_outcome": mixed_manifest["expected_outcome"],
        })
    for rel_path in sorted((batch_dir / "duplicate").glob("*/relationship.json")) if (batch_dir / "duplicate").exists() else []:
        relation = json.loads(rel_path.read_text(encoding="utf-8"))
        duplicates.append(relation)
        index_rows.append({
            "sample_kind": "duplicate",
            "sample_id": relation["sample_id"],
            "document_id": relation["duplicate_of_document_id"],
            "document_type": "duplicate",
            "relative_path": rel_path.parent.relative_to(batch_dir).as_posix(),
            "expected_outcome": relation["expected_outcome"],
        })
    _write_json(root / "duplicates.json", duplicates)
    with (batch_dir / "dataset_index.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["sample_kind", "sample_id", "document_id", "document_type", "relative_path", "expected_outcome"],
        )
        writer.writeheader()
        writer.writerows(index_rows)

    return {
        "documents": len(documents),
        "fields": len(fields),
        "classifications": len(classifications),
        "validations": len(validations),
        "relationships": len(relationships),
        "pages": len(pages),
        "mixed_documents": len(mixed_documents),
        "duplicates": len(duplicates),
        "index_rows": len(index_rows),
    }


def _upload_sources(batch_dir: Path) -> list[Path]:
    sources: list[Path] = []
    for root_name in ("documents", "mixed", "duplicate"):
        root = batch_dir / root_name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in INPUT_EXTENSIONS:
                continue
            if path.name in FORBIDDEN_UPLOAD_NAMES or path.name.endswith("_scan.pdf"):
                continue
            if "images" in path.relative_to(root).parts:
                continue
            sources.append(path)
    return sources


def create_clean_upload_archive(batch_dir: Path) -> Path:
    """Create a clean archive containing only accepted input artifact files."""
    archive_path = batch_dir.with_name(batch_dir.name + "-upload.zip")
    sources = _upload_sources(batch_dir)
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for source in sources:
            relative = source.relative_to(batch_dir).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        package_manifest = batch_dir / "manifest.json"
        if not package_manifest.is_file():
            raise FileNotFoundError("Upload package requires root manifest.json")
        info = zipfile.ZipInfo("manifest.json", date_time=(2020, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        archive.writestr(info, package_manifest.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return archive_path


def create_deterministic_full_archive(batch_dir: Path) -> Path:
    """Build the public Full Dataset ZIP using the THTAX acceptance folder contract.

    Internal generation artifacts (canonical JSON, per-document manifests and
    intermediate snapshots) remain in the local batch workspace, but are not
    exposed in the downloadable archive.
    """
    archive_path = batch_dir.with_suffix(".zip")
    entries: dict[str, bytes] = {}

    def add_file(archive_name: str, source: Path) -> None:
        if not source.is_file():
            raise FileNotFoundError(f"Required Full Dataset artifact is missing: {source}")
        if archive_name in entries:
            raise ValueError(f"Duplicate Full Dataset archive path: {archive_name}")
        entries[archive_name] = source.read_bytes()

    def add_json(archive_name: str, payload: Any) -> None:
        if archive_name in entries:
            raise ValueError(f"Duplicate Full Dataset archive path: {archive_name}")
        entries[archive_name] = json.dumps(
            payload, ensure_ascii=False, indent=2, sort_keys=True
        ).encode("utf-8")

    # One public folder per logical document. Internal JSON and manifests are
    # represented by the consolidated Ground Truth and root manifest instead.
    document_records = []
    documents_root = batch_dir / "documents"
    for canonical_path in sorted(documents_root.rglob("canonical.json")):
        document_dir = canonical_path.parent
        canonical = json.loads(canonical_path.read_text(encoding="utf-8"))
        document_id = canonical.get("document_id")
        document_type = canonical.get("document_type")
        folder_name = document_dir.name
        public_root = f"documents/{folder_name}"
        metadata = canonical.get("metadata") or {}
        extra = canonical.get("extra") or {}
        scenario = metadata.get("scenario") or extra.get("scenario") or {}
        if not isinstance(scenario, dict):
            scenario = {}

        # Select the document's primary representation. Scenario bundles use
        # role suffixes internally; the public filename follows its folder name.
        pdfs = sorted(p for p in document_dir.glob("*.pdf") if not p.name.endswith("_scan.pdf"))
        primary_pdf = next(
            (p for p in pdfs if p.stem in {folder_name, f"{folder_name}_root",
                                          f"{folder_name}_adjustment", f"{folder_name}_replacement"}),
            pdfs[0] if pdfs else None,
        )
        if not primary_pdf:
            raise ValueError(f"Document bundle has no primary PDF: {document_id}")
        add_file(f"{public_root}/{folder_name}.pdf", primary_pdf)
        for scan_pdf in sorted(document_dir.glob("*_scan.pdf")):
            add_file(f"{public_root}/{folder_name}_scan.pdf", scan_pdf)

        # Preserve the XML corresponding to the canonical document/scenario.
        xml_candidates = sorted(document_dir.glob("*.xml"))
        preferred_xml = next(
            (p for p in xml_candidates if p.stem == folder_name),
            next((p for p in xml_candidates if p.stem.endswith("_root")), None),
        )
        if not preferred_xml:
            raise ValueError(f"Document bundle has no XML artifact: {document_id}")
        add_file(f"{public_root}/{folder_name}.xml", preferred_xml)

        # Flatten page images into the document folder. The first page uses
        # the short canonical stem; subsequent pages retain their page number.
        image_root = document_dir / "images"
        page_mapping_path = document_dir / "pages.json"
        if page_mapping_path.is_file():
            page_mapping = json.loads(page_mapping_path.read_text(encoding="utf-8"))
            mapped_images = [
                document_dir / artifact
                for page in page_mapping.get("pages", [])
                for artifact in page.get("artifacts", [])
            ]
            image_files = sorted(set(mapped_images))
        else:
            image_files = sorted(image_root.glob("*")) if image_root.is_dir() else []
        for image_path in image_files:
            if not image_path.is_file() or image_path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                continue
            suffix = image_path.suffix.lower()
            match = re.search(r"page[_-]?(\d+)", image_path.stem, flags=re.IGNORECASE)
            page_no = int(match.group(1)) if match else 1
            image_name = (
                f"{folder_name}{suffix}" if page_no == 1
                else f"{folder_name}_page_{page_no:02d}{suffix}"
            )
            add_file(f"{public_root}/{image_name}", image_path)

        relationship = {
            key: value for key, value in {
                "scenario_id": metadata.get("scenario_id") or scenario.get("scenario_id"),
                "document_id": document_id,
                "document_type": document_type,
                "role": metadata.get("role") or scenario.get("role"),
                "related_document_id": metadata.get("references_document_id")
                    or scenario.get("root_document_id"),
                "reference_series": metadata.get("reference_series"),
                "reference_invoice_number": metadata.get("reference_invoice_number"),
                "reference_issue_date": metadata.get("reference_issue_date"),
                "root_invoice_type": metadata.get("root_invoice_type")
                    or scenario.get("root_invoice_type"),
                "scenario_expected": metadata.get("scenario_expected"),
            }.items() if value not in (None, "", {})
        }
        if document_type in {"adjustment_invoice", "replacement_invoice"}:
            add_json(f"{public_root}/relationship.json", relationship)

        public_artifacts = [
            f"{public_root}/{folder_name}.pdf",
            f"{public_root}/{folder_name}.xml",
        ]
        public_artifacts.extend(
            f"{public_root}/{folder_name}_scan.pdf"
            for _ in sorted(document_dir.glob("*_scan.pdf"))
        )
        for image_path in image_files:
            if not image_path.is_file() or image_path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                continue
            match = re.search(r"page[_-]?(\d+)", image_path.stem, flags=re.IGNORECASE)
            page_no = int(match.group(1)) if match else 1
            image_name = (
                f"{folder_name}{image_path.suffix.lower()}" if page_no == 1
                else f"{folder_name}_page_{page_no:02d}{image_path.suffix.lower()}"
            )
            public_artifacts.append(f"{public_root}/{image_name}")

        if document_type in {"adjustment_invoice", "replacement_invoice"}:
            public_artifacts.append(f"{public_root}/relationship.json")

        add_json(f"{public_root}/manifest.json", {
            "document_id": document_id,
            "document_type": document_type,
            "folder": f"{public_root}/",
            "artifacts": sorted(set(public_artifacts)),
            "relationship": relationship or None,
        })

        document_records.append({
            "document_id": document_id,
            "document_type": document_type,
            "folder": f"{public_root}/",
            "primary_pdf": f"{public_root}/{folder_name}.pdf",
            "xml": f"{public_root}/{folder_name}.xml",
            "relationship": relationship or None,
        })

    # Composite and duplicate samples keep their own per-sample folders.
    for root_name in ("mixed", "duplicate"):
        root = batch_dir / root_name
        if not root.is_dir():
            continue
        for source in sorted(p for p in root.rglob("*") if p.is_file()):
            if root_name == "duplicate" and source.name == "manifest.json":
                continue
            relative = source.relative_to(batch_dir).as_posix()
            add_file(relative, source)

    # The Full Dataset exposes exactly five consolidated Ground Truth files.
    gt_root = batch_dir / "ground_truth"
    gt_sources = {
        "documents.json": gt_root / "documents.json",
        "fields.json": gt_root / "fields.json",
        "classification.json": gt_root / "classification.json",
        "relationships.json": gt_root / "relationships.json",
        "pages.json": gt_root / "pages.json",
    }
    for filename, source in gt_sources.items():
        add_file(f"ground_truth/{filename}", source)

    index_path = batch_dir / "dataset_index.csv"
    add_file("dataset_index.csv", index_path)

    batch_manifest_path = batch_dir / "batch_manifest.json"
    package_manifest_path = batch_dir / "manifest.json"
    batch_manifest = json.loads(batch_manifest_path.read_text(encoding="utf-8"))
    package_manifest = json.loads(package_manifest_path.read_text(encoding="utf-8"))

    # Merge batch-level validation and quality gates into one public report.
    validation_path = batch_dir / "validation_report.json"
    validation_report = json.loads(validation_path.read_text(encoding="utf-8"))
    quality_path = batch_dir / "quality_report.json"
    if quality_path.is_file():
        quality_report = json.loads(quality_path.read_text(encoding="utf-8"))
        validation_report["quality_status"] = quality_report.get("status")
        validation_report["quality_checks"] = quality_report.get("checks", [])
        validation_report["quality_checks_passed"] = quality_report.get("checks_passed", 0)
        validation_report["quality_checks_failed"] = quality_report.get("checks_failed", 0)
    add_json("validation_report.json", validation_report)

    # Root manifest inventories every public artifact except itself.
    artifact_inventory = {
        name: {
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        for name, data in sorted(entries.items())
    }
    full_manifest = {
        "schema_version": "1.0",
        "dataset_id": batch_manifest.get("batch_id", batch_dir.name),
        "profile": "THTAX_FULL_DATASET",
        "synthetic": True,
        "seed": batch_manifest.get("seed"),
        "document_types": batch_manifest.get("document_types", []),
        "document_count": len(document_records),
        "documents": document_records,
        "mixed_samples": package_manifest.get("mixed_samples", []),
        "duplicates": package_manifest.get("duplicates", []),
        "package_contract": {
            "version": "1.0",
            "root_folder": "dataset",
            "document_layout": "documents/<document-folder>/<same-stem-artifacts>",
            "ground_truth_files": sorted(gt_sources),
            "root_files": [
                "manifest.json", "dataset_index.csv", "validation_report.json"
            ],
        },
        "artifacts": artifact_inventory,
    }
    add_json("manifest.json", full_manifest)

    required_root = {
        "manifest.json", "dataset_index.csv", "validation_report.json"
    }
    actual_root = {name for name in entries if "/" not in name}
    if actual_root != required_root:
        raise ValueError(
            f"Full Dataset root contract mismatch: expected {sorted(required_root)}, "
            f"got {sorted(actual_root)}"
        )
    required_ground_truth = {
        f"ground_truth/{name}" for name in gt_sources
    }
    actual_ground_truth = {
        name for name in entries if name.startswith("ground_truth/")
    }
    if actual_ground_truth != required_ground_truth:
        raise ValueError("Full Dataset Ground Truth catalog contract mismatch")

    # Enforce the per-folder artifact naming and sample-specific metadata rules.
    document_groups: dict[str, set[str]] = {}
    for name in entries:
        parts = Path(name).parts
        if len(parts) >= 3 and parts[0] == "documents":
            document_groups.setdefault(parts[1], set()).add(parts[-1])
    for folder_name, filenames in document_groups.items():
        if not re.fullmatch(
            r"(?:tax_invoice|sales_invoice|adjustment_invoice|replacement_invoice|state_budget_payment|tax_notice|fee_receipt|pit_withholding)\d{3}",
            folder_name,
        ):
            raise ValueError(f"Document folder must use a semantic type and three digits: {folder_name}")
        for filename in filenames:
            if filename in {"relationship.json", "manifest.json"}:
                continue
            stem = Path(filename).stem
            allowed_stems = {
                folder_name,
                f"{folder_name}_scan",
                f"{folder_name}-layout-b",
            }
            is_page_image = re.fullmatch(
                rf"{re.escape(folder_name)}_page_\d{{2,}}",
                stem,
            ) is not None
            if stem not in allowed_stems and not is_page_image:
                raise ValueError(
                    f"Document artifact stem does not match folder {folder_name}: {filename}"
                )
            if Path(filename).suffix.lower() not in {".pdf", ".xml", ".jpg", ".jpeg", ".png"}:
                raise ValueError(
                    f"Unexpected public document artifact in {folder_name}: {filename}"
                )
        if f"{folder_name}.pdf" not in filenames or f"{folder_name}.xml" not in filenames:
            raise ValueError(f"Document folder must contain matching PDF and XML: {folder_name}")
        if folder_name.startswith(("adjustment_invoice", "replacement_invoice")):
            if "relationship.json" not in filenames:
                raise ValueError(f"Related invoice folder is missing relationship.json: {folder_name}")
        elif "relationship.json" in filenames:
            raise ValueError(f"Unexpected relationship.json in document folder: {folder_name}")

    mixed_groups: dict[str, set[str]] = {}
    duplicate_groups: dict[str, set[str]] = {}
    for name in entries:
        parts = Path(name).parts
        if len(parts) >= 3 and parts[0] == "mixed":
            mixed_groups.setdefault(parts[1], set()).add(parts[-1])
        if len(parts) >= 3 and parts[0] == "duplicate":
            duplicate_groups.setdefault(parts[1], set()).add(parts[-1])
    for folder_name, filenames in mixed_groups.items():
        if not re.fullmatch(r"mixed\d{3}", folder_name):
            raise ValueError(f"Mixed folder must use sequential mixedNNN naming: {folder_name}")
        if "manifest.json" not in filenames or f"{folder_name}.pdf" not in filenames:
            raise ValueError(f"Mixed sample must contain its PDF and manifest: {folder_name}")
        if filenames - {"manifest.json", f"{folder_name}.pdf"}:
            raise ValueError(f"Unexpected artifact in mixed sample: {folder_name}")
    for folder_name, filenames in duplicate_groups.items():
        if not re.fullmatch(r"DUP-\d{3}", folder_name):
            raise ValueError(f"Duplicate folder must use sequential DUP-NNN naming: {folder_name}")
        artifacts = {
            name for name in filenames
            if Path(name).suffix.lower() in {".pdf", ".jpg", ".jpeg", ".png"}
        }
        if "relationship.json" not in filenames or len(artifacts) != 1:
            raise ValueError(f"Duplicate sample must contain one artifact and relationship.json: {folder_name}")
        if filenames != artifacts | {"relationship.json"}:
            raise ValueError(f"Unexpected artifact in duplicate sample: {folder_name}")

    with zipfile.ZipFile(
        archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for name, data in sorted(entries.items()):
            info = zipfile.ZipInfo(f"dataset/{name}", date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(
                info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    return archive_path

def validate_dataset_quality(
    batch_dir: Path,
    upload_archive: Path,
    mixed_manifest: dict[str, Any] | None = None,
    duplicate_relation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "status": "passed" if passed else "failed", "detail": detail})

    docs_root = batch_dir / "documents"
    canonical_paths = sorted(docs_root.rglob("canonical.json")) if docs_root.exists() else []
    document_ids = []
    for path in canonical_paths:
        try:
            canonical = json.loads(path.read_text(encoding="utf-8"))
            document_ids.append(canonical.get("document_id"))
        except (OSError, json.JSONDecodeError):
            document_ids.append(None)
    add("unique_document_ids", all(document_ids) and len(document_ids) == len(set(document_ids)),
        f"{len(document_ids)} canonical documents; {len(set(document_ids))} unique IDs.")

    content_fingerprints: dict[str, str] = {}
    content_collisions: list[dict[str, str]] = []
    for canonical_path in canonical_paths:
        try:
            canonical = json.loads(canonical_path.read_text(encoding="utf-8"))
            fingerprint = _business_content_fingerprint(canonical)
            document_id = str(canonical.get("document_id") or canonical_path.parent.name)
            previous = content_fingerprints.get(fingerprint)
            if previous:
                content_collisions.append({
                    "document_id": document_id,
                    "same_content_as": previous,
                })
            else:
                content_fingerprints[fingerprint] = document_id
        except (OSError, json.JSONDecodeError):
            content_collisions.append({
                "document_id": canonical_path.parent.name,
                "same_content_as": "unreadable_canonical",
            })

    mixed_content_collisions: list[dict[str, str]] = []
    if mixed_manifest:
        for component in mixed_manifest.get("components", []):
            doc_id = component.get("document_id", "")
            gt_path = batch_dir / "ground_truth" / "mixed_documents" / f"{doc_id}.json"
            try:
                mixed_record = json.loads(gt_path.read_text(encoding="utf-8"))
                canonical = mixed_record["canonical"]
                fingerprint = _business_content_fingerprint(canonical)
                previous = content_fingerprints.get(fingerprint)
                if previous:
                    mixed_content_collisions.append({
                        "document_id": doc_id,
                        "same_content_as": previous,
                    })
                else:
                    content_fingerprints[fingerprint] = doc_id
            except (OSError, KeyError, json.JSONDecodeError):
                mixed_content_collisions.append({
                    "document_id": doc_id,
                    "same_content_as": "missing_mixed_ground_truth",
                })
    add(
        "unique_business_content",
        not content_collisions and not mixed_content_collisions,
        f"Document collisions: {content_collisions[:5]}; mixed collisions: {mixed_content_collisions[:5]}",
    )

    multi_page_errors = []
    for canonical_path in canonical_paths:
        try:
            canonical = json.loads(canonical_path.read_text(encoding="utf-8"))
            manifest_path = canonical_path.parent / "manifest.json"
            document_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if document_manifest.get("is_multi_page"):
                pages_path = canonical_path.parent / "pages.json"
                page_data = json.loads(pages_path.read_text(encoding="utf-8"))
                primary_pdf = canonical_path.parent / document_manifest["primary_input_artifact"]
                with pymupdf.open(primary_pdf) as pdf:
                    if pdf.page_count <= 1 or pdf.page_count != page_data.get("page_count"):
                        multi_page_errors.append(canonical.get("document_id", canonical_path.parent.name))
                page_rows = page_data.get("pages") or []
                if [row.get("page_number") for row in page_rows] != list(range(1, len(page_rows) + 1)):
                    multi_page_errors.append(canonical.get("document_id", canonical_path.parent.name))
        except (OSError, KeyError, json.JSONDecodeError):
            multi_page_errors.append(canonical_path.parent.name)
    add(
        "multi_page_render_and_mapping",
        not multi_page_errors,
        f"Invalid multi-page rendering/mapping: {multi_page_errors[:10]}",
    )

    missing_or_corrupt = []
    hash_mismatches = []
    for manifest_path in sorted(docs_root.rglob("manifest.json")) if docs_root.exists() else []:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            missing_or_corrupt.append(str(manifest_path))
            continue
        document_dir = manifest_path.parent
        for relative, expected in (manifest.get("artifacts") or {}).items():
            candidate = (document_dir / relative).resolve()
            if not candidate.is_relative_to(document_dir.resolve()) or not candidate.is_file():
                missing_or_corrupt.append(f"{document_dir.name}/{relative}")
                continue
            if sha256_file(candidate) != expected.get("sha256"):
                hash_mismatches.append(f"{document_dir.name}/{relative}")
    add("document_artifacts_exist", not missing_or_corrupt, f"Missing/unsafe: {missing_or_corrupt[:10]}")
    add("document_artifact_hashes", not hash_mismatches, f"Hash mismatches: {hash_mismatches[:10]}")

    mixed_ok = True
    if mixed_manifest:
        components = mixed_manifest.get("components", [])
        embedded_ids = [item.get("document_id") for item in components]
        page_ranges = sorted(
            (item.get("page_start"), item.get("page_end"))
            for item in components
        )
        next_page = 1
        ranges_ok = True
        for page_start, page_end in page_ranges:
            if page_start != next_page or page_end < page_start:
                ranges_ok = False
                break
            next_page = page_end + 1
        ranges_ok = ranges_ok and next_page - 1 == mixed_manifest.get("page_count")
        mixed_ok = (
            all(embedded_ids)
            and len(embedded_ids) == len(set(embedded_ids))
            and not (set(embedded_ids) & set(document_ids))
            and ranges_ok
        )
    add("mixed_component_identity_and_pages", mixed_ok,
        "Mixed component IDs are unique; page ranges are contiguous, ordered and cover the PDF." if mixed_ok else "Mixed IDs collide or page ranges are missing, overlapping or out of bounds.")

    duplicate_ok = True
    if duplicate_relation:
        source = batch_dir / duplicate_relation["source_artifact"]
        duplicate = batch_dir / duplicate_relation["duplicate_artifact"]
        duplicate_ok = (
            source.is_file()
            and duplicate.is_file()
            and duplicate_relation["duplicate_of_document_id"] in set(document_ids)
            and sha256_file(source) == sha256_file(duplicate)
        )
    add("duplicate_reference_integrity", duplicate_ok,
        "Intentional duplicate resolves to an existing source and bytes match." if duplicate_ok else "Duplicate relationship or bytes do not match.")

    expected_uploads = {
        path.relative_to(batch_dir).as_posix(): sha256_file(path)
        for path in _upload_sources(batch_dir)
    }
    package_manifest_path = batch_dir / "manifest.json"
    if package_manifest_path.is_file():
        expected_uploads["manifest.json"] = sha256_file(package_manifest_path)
    upload_ok = True
    upload_errors = []
    try:
        with zipfile.ZipFile(upload_archive) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                upload_errors.append("duplicate archive paths")
            if set(names) != set(expected_uploads):
                upload_errors.append("archive membership differs from input artifact set")
            forbidden = [
                name for name in names
                if (
                    (name != "manifest.json" and Path(name).name == "manifest.json")
                    or Path(name).name in FORBIDDEN_UPLOAD_NAMES
                    or "ground_truth" in Path(name).parts
                    or "canonical" in Path(name).name
                    or Path(name).name in {"validation_report.json", "quality_report.json", "batch_manifest.json"}
                )
            ]
            if forbidden:
                upload_errors.append(f"label leakage: {forbidden[:10]}")
            for name, expected_hash in expected_uploads.items():
                if name in names and hashlib.sha256(archive.read(name)).hexdigest() != expected_hash:
                    upload_errors.append(f"upload bytes differ: {name}")
    except (OSError, zipfile.BadZipFile) as exc:
        upload_errors.append(str(exc))
    upload_ok = not upload_errors
    add("clean_upload_archive", upload_ok, "; ".join(upload_errors) or "Only declared input files; bytes match Full Dataset.")

    manifest_ok = False
    manifest_detail = "Root manifest missing or malformed."
    try:
        package_manifest = json.loads(package_manifest_path.read_text(encoding="utf-8"))
        manifest_documents = package_manifest.get("documents", [])
        manifest_ids = [item.get("document_id") for item in manifest_documents]
        manifest_inputs = {
            item.get("path"): item.get("sha256")
            for item in package_manifest.get("input_artifacts", [])
        }
        source_ids = set(document_ids)
        relation_targets = [
            item.get("relationship", {}).get("related_document_id")
            for item in manifest_documents
            if item.get("relationship", {}).get("related_document_id")
        ]
        duplicate_rows = package_manifest.get("duplicates", [])
        duplicates_ok = all(
            item.get("duplicate_of_document_id") in source_ids
            and item.get("source_artifact") in manifest_inputs
            and item.get("duplicate_artifact") in manifest_inputs
            and manifest_inputs.get(item.get("source_artifact")) == item.get("sha256")
            and manifest_inputs.get(item.get("duplicate_artifact")) == item.get("sha256")
            for item in duplicate_rows
        )
        mixed_rows = package_manifest.get("mixed_samples", [])
        mixed_ok = all(
            item.get("path") in manifest_inputs
            and manifest_inputs.get(item.get("path")) == item.get("sha256")
            and all(component.get("document_id") and component.get("page_start") and component.get("page_end")
                    for component in item.get("components", []))
            for item in mixed_rows
        )
        safe_keys = {"schema_version", "dataset_id", "profile", "seed", "generator_version",
                     "synthetic", "documents", "mixed_samples", "duplicates", "input_artifacts"}
        leaked_keys = set(package_manifest) - safe_keys
        manifest_ok = (
            package_manifest.get("schema_version") == "1.0"
            and len(manifest_ids) == len(set(manifest_ids))
            and set(manifest_inputs) == set(expected_uploads) - {"manifest.json"}
            and all(manifest_inputs[path] == expected_uploads[path] for path in manifest_inputs)
            and all(target in source_ids for target in relation_targets)
            and duplicates_ok
            and mixed_ok
            and not leaked_keys
            and not any("ground_truth" in str(key).lower() or "expected" in str(key).lower()
                        for key in package_manifest)
        )
        manifest_detail = (
            f"Upload manifest maps {len(manifest_ids)} logical documents and "
            f"{len(manifest_inputs)} input artifacts; relationship targets resolve."
            if manifest_ok else "Upload manifest coverage, relationship resolution, or leakage check failed."
        )
    except (OSError, AttributeError, TypeError, json.JSONDecodeError):
        pass
    add("upload_manifest_integrity_and_relationships", manifest_ok, manifest_detail)

    gt_docs_path = batch_dir / "ground_truth" / "documents.json"
    gt_fields_path = batch_dir / "ground_truth" / "fields.json"
    try:
        gt_docs = json.loads(gt_docs_path.read_text(encoding="utf-8"))
        gt_fields = json.loads(gt_fields_path.read_text(encoding="utf-8"))
        gt_relationships = json.loads((batch_dir / "ground_truth" / "relationships.json").read_text(encoding="utf-8"))
        gt_pages = json.loads((batch_dir / "ground_truth" / "pages.json").read_text(encoding="utf-8"))
        gt_ok = (
            isinstance(gt_docs, list)
            and isinstance(gt_fields, list)
            and isinstance(gt_relationships, list)
            and isinstance(gt_pages, list)
            and len(gt_docs) >= len(canonical_paths)
        )
    except (OSError, json.JSONDecodeError):
        gt_ok = False
    add("ground_truth_catalogs", gt_ok, f"Document records and field-level labels: {len(gt_docs) if gt_ok else 0}.")

    return {
        "status": "passed" if all(item["status"] == "passed" for item in checks) else "failed",
        "sample_count": len(canonical_paths),
        "checks_passed": sum(item["status"] == "passed" for item in checks),
        "checks_failed": sum(item["status"] == "failed" for item in checks),
        "checks": checks,
    }



def _business_content_fingerprint(canonical: dict[str, Any]) -> str:
    """Fingerprint business identity/content while ignoring generated UUIDs and paths."""
    metadata = canonical.get("metadata") or {}
    seller = canonical.get("seller") or {}
    buyer = canonical.get("buyer") or {}
    line_items = canonical.get("lines") or canonical.get("items") or []
    normalized_items = []
    for item in line_items:
        if not isinstance(item, dict):
            continue
        normalized_items.append({
            "name": str(item.get("name", "")).strip().casefold(),
            "unit": str(item.get("unit", "")).strip().casefold(),
            "quantity": str(item.get("quantity", "")),
            "unit_price": str(item.get("unit_price", "")),
            "amount": str(item.get("amount", item.get("amount_before_tax", ""))),
            "vat_rate": str(item.get("vat_rate", "")),
        })
    identity = {
        "document_type": canonical.get("document_type"),
        "issue_date": canonical.get("issue_date"),
        "form_number": canonical.get("form_number") or metadata.get("form_number"),
        "series": canonical.get("series") or metadata.get("series"),
        "invoice_number": canonical.get("invoice_number") or metadata.get("invoice_number"),
        "reference_code": canonical.get("reference_code"),
        "seller": {
            "name": seller.get("name") or canonical.get("issuer_name"),
            "tax_code": seller.get("tax_code") or canonical.get("issuer_tax_code"),
        },
        "buyer": {
            "name": buyer.get("name") or canonical.get("recipient_name"),
            "tax_code": buyer.get("tax_code") or canonical.get("recipient_tax_code"),
        },
        "total": str(canonical.get("grand_total", canonical.get("total_amount", ""))),
        "items": normalized_items,
    }
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def write_package_manifest(
    batch_dir: Path,
    mixed_manifest: dict[str, Any] | None = None,
    duplicate_relation: dict[str, Any] | None = None,
) -> Path:
    """Write an upload-safe manifest: identities, paths, hashes and relationships only."""
    batch_manifest_path = batch_dir / "batch_manifest.json"
    batch_manifest = json.loads(batch_manifest_path.read_text(encoding="utf-8"))
    documents = []
    for canonical_path in sorted((batch_dir / "documents").rglob("canonical.json")):
        canonical = json.loads(canonical_path.read_text(encoding="utf-8"))
        metadata = canonical.get("metadata") or {}
        extra = canonical.get("extra") or {}
        scenario = metadata.get("scenario") or extra.get("scenario") or {}
        if not isinstance(scenario, dict):
            scenario = {}
        document_id = canonical.get("document_id")
        related_id = metadata.get("references_document_id") or scenario.get("root_document_id")
        artifact_paths = [
            path.relative_to(batch_dir).as_posix()
            for path in _upload_sources(batch_dir)
            if path.is_relative_to(canonical_path.parent)
        ]
        documents.append({
            "document_id": document_id,
            "document_type": canonical.get("document_type"),
            "folder": canonical_path.parent.relative_to(batch_dir).as_posix(),
            "folder_name": canonical_path.parent.name,
            "artifacts": artifact_paths,
            "relationship": {
                key: value
                for key, value in {
                    "scenario_id": metadata.get("scenario_id") or scenario.get("scenario_id"),
                    "role": metadata.get("role") or scenario.get("role"),
                    "related_document_id": related_id,
                    "reference_series": metadata.get("reference_series"),
                    "reference_invoice_number": metadata.get("reference_invoice_number"),
                }.items()
                if value not in (None, "")
            },
        })

    reverse_links: dict[str, list[str]] = {}
    for item in documents:
        related_id = item["relationship"].get("related_document_id")
        if related_id:
            reverse_links.setdefault(related_id, []).append(item["document_id"])
    for item in documents:
        related = item["document_id"]
        if related in reverse_links:
            item["relationship"]["related_document_ids"] = sorted(reverse_links[related])

    input_artifacts = [
        {
            "path": path.relative_to(batch_dir).as_posix(),
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
        }
        for path in _upload_sources(batch_dir)
    ]
    mixed_samples = []
    if mixed_manifest:
        mixed_samples.append({
            "sample_id": mixed_manifest["sample_id"],
            "path": f'mixed/{mixed_manifest["sample_id"].lower().replace("-", "")}/{mixed_manifest["file"]}',
            "sha256": mixed_manifest["sha256"],
            "page_count": mixed_manifest["page_count"],
            "components": [
                {key: component[key] for key in ("document_id", "document_type", "page_start", "page_end")}
                for component in mixed_manifest.get("components", [])
            ],
        })
    duplicates = []
    if duplicate_relation:
        duplicates.append({
            key: duplicate_relation[key]
            for key in (
                "sample_id", "duplicate_of_document_id", "source_artifact",
                "duplicate_artifact", "duplicate_mode", "sha256",
            )
            if key in duplicate_relation
        })

    payload = {
        "schema_version": "1.0",
        "dataset_id": batch_manifest.get("batch_id", batch_dir.name),
        "profile": "general_dataset",
        "seed": batch_manifest.get("seed"),
        "generator_version": "0.2.0",
        "synthetic": True,
        "documents": documents,
        "mixed_samples": mixed_samples,
        "duplicates": duplicates,
        "input_artifacts": input_artifacts,
    }
    path = batch_dir / "manifest.json"
    _write_json(path, payload)
    return path

def finalize_dataset_quality(
    batch_dir: Path,
    mixed_manifest: dict[str, Any] | None = None,
    duplicate_relation: dict[str, Any] | None = None,
) -> tuple[Path, Path, dict[str, Any]]:
    catalogs = write_ground_truth_catalogs(batch_dir, mixed_manifest=mixed_manifest)
    write_package_manifest(
        batch_dir,
        mixed_manifest=mixed_manifest,
        duplicate_relation=duplicate_relation,
    )
    upload = create_clean_upload_archive(batch_dir)
    report = validate_dataset_quality(
        batch_dir,
        upload,
        mixed_manifest=mixed_manifest,
        duplicate_relation=duplicate_relation,
    )
    report["ground_truth_catalogs"] = catalogs
    _write_json(batch_dir / "quality_report.json", report)
    if report["status"] != "passed":
        raise ValueError(
            "Dataset quality validation failed: "
            + "; ".join(
                item["check"] + ": " + item["detail"]
                for item in report["checks"]
                if item["status"] != "passed"
            )
        )
    full = create_deterministic_full_archive(batch_dir)
    return full, upload, report
