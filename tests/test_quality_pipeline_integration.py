import csv
import hashlib
import json
import zipfile
from pathlib import Path

from dataset_generator import batch_generator


COMPANY = {
    "id": "quality-integration-company",
    "name": "Công ty kiểm thử chất lượng",
    "legal_name": "CÔNG TY KIỂM THỬ CHẤT LƯỢNG (GIẢ LẬP)",
    "tax_code": "9912345678",
    "industry": "Software",
    "address": "Địa chỉ giả lập",
}


def test_create_batch_integrates_quality_pipeline_and_upload_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_generator, "OUTPUT_ROOT", tmp_path)

    full_archive = batch_generator.create_batch(
        company=COMPANY,
        document_types=["vat_invoice"],
        direction="incoming",
        count_per_type=1,
        seed=20261230,
        include_negative=False,
    )
    batch_dir = full_archive.with_suffix("")
    upload_archive = batch_dir.with_name(f"{batch_dir.name}-upload.zip")

    assert full_archive.is_file()
    assert upload_archive.is_file()
    assert (batch_dir / "quality_report.json").is_file()
    assert (batch_dir / "manifest.json").is_file()
    assert (batch_dir / "dataset_index.csv").is_file()

    package_manifest = json.loads((batch_dir / "manifest.json").read_text(encoding="utf-8"))
    assert len(package_manifest["documents"]) == 1
    document = package_manifest["documents"][0]
    document_dir = batch_dir / document["folder"]

    page_data = json.loads((document_dir / "pages.json").read_text(encoding="utf-8"))
    assert page_data["is_multi_page"] is True
    assert page_data["page_count"] > 1
    assert len(page_data["pages"]) == page_data["page_count"]
    assert all((document_dir / artifact).is_file()
               for page in page_data["pages"] for artifact in page["artifacts"])

    duplicate_dirs = list((batch_dir / "duplicate").glob("DUP-*"))
    assert len(duplicate_dirs) == 1
    assert duplicate_dirs[0].name == "DUP-001"
    duplicate_relation = json.loads(
        (duplicate_dirs[0] / "relationship.json").read_text(encoding="utf-8")
    )
    assert duplicate_relation["duplicate_of_document_id"] == document["document_id"]
    assert duplicate_relation["sample_id"] == "DUP-001"
    duplicate_artifacts = [path for path in duplicate_dirs[0].iterdir() if path.is_file() and path.name != "relationship.json"]
    assert [path.name for path in duplicate_artifacts] == ["DUP-001.pdf"]

    report = json.loads((batch_dir / "quality_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "passed"
    check_status = {item["check"]: item["status"] for item in report["checks"]}
    assert check_status["unique_business_content"] == "passed"
    assert check_status["multi_page_render_and_mapping"] == "passed"
    assert check_status["duplicate_reference_integrity"] == "passed"
    assert check_status["upload_manifest_integrity_and_relationships"] == "passed"

    with zipfile.ZipFile(upload_archive) as upload:
        upload_names = set(upload.namelist())
        assert "manifest.json" in upload_names
        assert any(name.startswith("documents/") and name.endswith(".pdf") for name in upload_names)
        assert any(name.startswith("documents/") and name.endswith(".xml") for name in upload_names)
        assert any(name.startswith("duplicate/") and name.endswith(".pdf") for name in upload_names)
        assert not any("ground_truth" in name for name in upload_names)
        assert not any(name.endswith("canonical.json") for name in upload_names)
        assert not any(name.endswith("_scan.pdf") for name in upload_names)
        assert not any(name.endswith("quality_report.json") for name in upload_names)

        for item in package_manifest["input_artifacts"]:
            data = upload.read(item["path"])
            assert hashlib.sha256(data).hexdigest() == item["sha256"]

    with zipfile.ZipFile(full_archive) as full:
        full_names = set(full.namelist())

    assert "dataset/manifest.json" in full_names
    assert "dataset/dataset_index.csv" in full_names
    assert "dataset/validation_report.json" in full_names
    assert not any(name.startswith("dataset/batch_manifest") for name in full_names)
    assert not any(name.startswith("dataset/quality_report") for name in full_names)
    assert {
        "dataset/ground_truth/documents.json",
        "dataset/ground_truth/fields.json",
        "dataset/ground_truth/classification.json",
        "dataset/ground_truth/relationships.json",
        "dataset/ground_truth/pages.json",
    }.issubset(full_names)
    assert not any(name.startswith("dataset/ground_truth/") and name.rsplit("/", 1)[-1] not in {
        "documents.json", "fields.json", "classification.json", "relationships.json", "pages.json"
    } for name in full_names)
    assert all(name.startswith("dataset/") for name in full_names)

    document_files = [
        name for name in full_names
        if name.startswith("dataset/documents/") and not name.endswith("/")
    ]
    assert document_files
    assert all(
        Path(name).name in {"manifest.json", "relationship.json"}
        or Path(name).suffix.lower() in {".pdf", ".xml", ".jpg", ".jpeg", ".png"}
        for name in document_files
    )
    assert any(name.endswith("_scan.pdf") for name in document_files)
    assert any(name.endswith(".xml") for name in document_files)
    assert any(name.endswith(".pdf") for name in document_files)
    assert any(name.endswith(".jpg") for name in document_files)
    assert any(name.endswith(".png") for name in document_files)
    for name in document_files:
        relative = Path(name).relative_to("dataset/documents")
        folder = relative.parts[0]
        filename = relative.name
        assert filename in {"relationship.json", "manifest.json"} or filename.startswith(folder)

    # Mixed samples are generated only when VAT, sales invoice and fee receipt
    # are all explicitly selected. This test requests VAT only.
    mixed_files = [name for name in full_names if name.startswith("dataset/mixed/")]
    assert not mixed_files
    duplicate_files = [name for name in full_names if name.startswith("dataset/duplicate/")]
    assert duplicate_files
    assert any(name.endswith("/relationship.json") for name in duplicate_files)
    assert not any(name.endswith("/manifest.json") for name in duplicate_files)



def test_upload_manifest_preserves_adjustment_original_relationship(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_generator, "OUTPUT_ROOT", tmp_path)

    full_archive = batch_generator.create_batch(
        company=COMPANY,
        document_types=["vat_invoice", "adjustment_invoice"],
        direction="incoming",
        count_per_type=1,
        seed=20261231,
        include_negative=False,
        allow_unverified=True,
        adjustment_original_type="vat_invoice",
        counts_by_type={"vat_invoice": 1, "adjustment_invoice": 1},
    )
    batch_dir = full_archive.with_suffix("")
    package_manifest = json.loads((batch_dir / "manifest.json").read_text(encoding="utf-8"))
    by_type = {}
    for item in package_manifest["documents"]:
        by_type.setdefault(item["document_type"], []).append(item)

    adjustment = by_type["adjustment_invoice"][0]
    original_id = adjustment["relationship"]["related_document_id"]
    original = next(item for item in by_type["vat_invoice"] if item["document_id"] == original_id)

    upload_archive = batch_dir.with_name(f"{batch_dir.name}-upload.zip")
    with zipfile.ZipFile(upload_archive) as upload:
        names = set(upload.namelist())
    assert set(original["artifacts"]).issubset(names)
    assert set(adjustment["artifacts"]).issubset(names)
    assert "manifest.json" in names

    with zipfile.ZipFile(full_archive) as full:
        full_names = set(full.namelist())
        relationship_path = (
            f"dataset/documents/{adjustment['folder_name']}/relationship.json"
        )
        assert relationship_path in full_names
        relationship = json.loads(full.read(relationship_path).decode("utf-8"))
        assert relationship["document_id"] == adjustment["document_id"]
        assert relationship["related_document_id"] == original["document_id"]
        assert (
            f"dataset/documents/{adjustment['folder_name']}/"
            f"{adjustment['folder_name']}.pdf"
        ) in full_names
        assert (
            f"dataset/documents/{adjustment['folder_name']}/"
            f"{adjustment['folder_name']}.xml"
        ) in full_names


def test_mixed_dataset_has_unique_components_and_page_level_ground_truth(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_generator, "OUTPUT_ROOT", tmp_path)

    full_archive = batch_generator.create_batch(
        company=COMPANY,
        document_types=["vat_invoice", "sales_invoice", "fee_receipt"],
        direction="outgoing",
        count_per_type=1,
        seed=20261232,
        include_negative=False,
        allow_unverified=True,
        counts_by_type={
            "vat_invoice": 1,
            "sales_invoice": 1,
            "fee_receipt": 1,
        },
    )
    batch_dir = full_archive.with_suffix("")
    mixed_dirs = list((batch_dir / "mixed").glob("mixed*"))
    assert len(mixed_dirs) == 1
    assert mixed_dirs[0].name == "mixed001"

    mixed_manifest = json.loads(
        (mixed_dirs[0] / "manifest.json").read_text(encoding="utf-8")
    )
    assert len(mixed_manifest["components"]) == 3
    assert len({item["document_id"] for item in mixed_manifest["components"]}) == 3
    assert mixed_manifest["components"][0]["page_start"] == 1
    assert mixed_manifest["components"][-1]["page_end"] == mixed_manifest["page_count"]

    gt_root = batch_dir / "ground_truth"
    mixed_ground_truth = json.loads((gt_root / "mixed_documents.json").read_text(encoding="utf-8"))
    field_rows = json.loads((gt_root / "fields.json").read_text(encoding="utf-8"))
    component_ids = {item["document_id"] for item in mixed_manifest["components"]}
    assert component_ids.issubset({item["document_id"] for item in mixed_ground_truth})
    assert component_ids.issubset({item["document_id"] for item in field_rows})

    report = json.loads((batch_dir / "quality_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "passed"
    status = {item["check"]: item["status"] for item in report["checks"]}
    assert status["unique_business_content"] == "passed"
    assert status["mixed_component_identity_and_pages"] == "passed"
    assert status["upload_manifest_integrity_and_relationships"] == "passed"

    package_manifest = json.loads((batch_dir / "manifest.json").read_text(encoding="utf-8"))
    assert len(package_manifest["mixed_samples"]) == 1
    assert len(package_manifest["mixed_samples"][0]["components"]) == 3

    upload_archive = batch_dir.with_name(f"{batch_dir.name}-upload.zip")
    with zipfile.ZipFile(upload_archive) as upload:
        upload_names = set(upload.namelist())
        mixed_pdf = package_manifest["mixed_samples"][0]["path"]
        assert mixed_pdf in upload_names
        assert "manifest.json" in upload_names
        assert not any("ground_truth" in name for name in upload_names)
