import hashlib
import json
import zipfile
import xml.etree.ElementTree as ET

from dataset_generator.bundle_tools import (
    add_xml_and_refresh_manifest,
    create_upload_archive,
)
from dataset_generator.xml_exporter import canonical_to_xml, adjustment_scenario_to_xml
from dataset_generator.batch_generator import _short_document_base


def test_canonical_xml_is_well_formed_and_escapes_text():
    payload = {
        "document_id": "doc-1",
        "document_type": "vat_invoice",
        "issue_date": "2026-11-25",
        "seller": {"name": "A & B", "tax_code": "0123456789"},
        "buyer": {"name": "Buyer", "tax_code": ""},
        "lines": [{"name": "Item <one>", "quantity": "2", "amount": "100"}],
        "totals": {"subtotal": "100", "grand_total": "100"},
        "metadata": {"scenario_expected": {"final_total": "110"}},
    }

    root = ET.fromstring(canonical_to_xml(payload))
    assert root.findtext("DocumentId") == "doc-1"
    assert root.find("Parties/Seller/name").text == "A & B"
    assert root.find("LineItems/Line/name").text == "Item <one>"
    assert root.attrib["schemaStatus"] == "unverified"
    assert root.findtext("Metadata/scenario_expected/final_total") == "110"


def test_add_xml_refreshes_artifact_hashes(tmp_path):
    doc_dir = tmp_path / "doc-1"
    doc_dir.mkdir()
    canonical = {
        "document_id": "doc-1",
        "document_type": "sales_invoice",
        "issue_date": "2026-11-25",
        "issuer_name": "Issuer",
        "recipient_name": "Recipient",
        "items": [],
        "total_amount": "10",
    }
    (doc_dir / "canonical.json").write_text(
        json.dumps(canonical), encoding="utf-8"
    )
    (doc_dir / "document.pdf").write_bytes(b"%PDF-test")
    (doc_dir / "manifest.json").write_text(
        json.dumps({"document_id": "doc-1", "artifacts": {}}),
        encoding="utf-8",
    )

    xml_path = add_xml_and_refresh_manifest(doc_dir)
    manifest = json.loads((doc_dir / "manifest.json").read_text(encoding="utf-8"))

    assert ET.parse(xml_path).getroot().findtext("DocumentId") == "doc-1"
    assert manifest["xml_schema_verified"] is False
    assert manifest["artifacts"]["document.xml"]["mime_type"] == "application/xml"
    assert manifest["artifacts"]["document.xml"]["sha256"] == hashlib.sha256(
        xml_path.read_bytes()
    ).hexdigest()


def test_upload_archive_excludes_ground_truth_and_scan(tmp_path):
    batch = tmp_path / "batch-1"
    doc_dir = batch / "documents" / "doc-1"
    doc_dir.mkdir(parents=True)
    files = {
        "document.pdf": b"%PDF-input",
        "document.xml": b"<root />",
        "invoice_scan.pdf": b"%PDF-scan",
        "ground_truth.json": b'{"answer": 1}',
        "canonical.json": b'{"source": true}',
    }
    for name, data in files.items():
        (doc_dir / name).write_bytes(data)
    manifest = {
        "document_id": "doc-1",
        "artifacts": {name: {} for name in files},
    }
    (doc_dir / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )

    archive = create_upload_archive(batch)
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())

    assert "documents/doc-1/document.pdf" in names
    assert "documents/doc-1/document.xml" in names
    assert not any("ground_truth" in name for name in names)
    assert not any("canonical" in name for name in names)
    assert not any("scan" in name for name in names)


def test_adjustment_scenario_links_original_and_signed_delta(tmp_path, monkeypatch):
    from dataset_generator import batch_generator

    monkeypatch.setattr(batch_generator, "OUTPUT_ROOT", tmp_path)
    archive = batch_generator.create_batch(
        company={
            "id": "company-test",
            "name": "Test",
            "legal_name": "TEST COMPANY",
            "tax_code": "9901111222",
            "address": "Synthetic address",
        },
        document_types=["adjustment_invoice"],
        direction="incoming",
        count_per_type=1,
        seed=42,
        include_negative=False,
        allow_unverified=True,
    )
    batch_dir = tmp_path / "company-test" / archive.stem
    manifest = json.loads((batch_dir / "batch_manifest.json").read_text(encoding="utf-8"))
    records = manifest["documents"]
    original = next(item for item in records if item.get("scenario_role") == "original")
    adjustment = next(item for item in records if item["document_type"] == "adjustment_invoice")
    assert adjustment["related_document_id"] == original["document_id"]
    assert adjustment["filename_code"] == original["filename_code"]
    assert len(adjustment["filename_code"]) == 3
    assert adjustment["filename_code"].isdigit()
    assert 1 <= int(adjustment["filename_code"]) <= 999
    assert manifest["filename_code_policy"] == "random_001_999_unique_per_document_type_no_collision_suffix"
    original_gt = json.loads(
        (batch_dir / original["relative_path"] / "ground_truth.json").read_text(encoding="utf-8")
    )
    assert original_gt["relationships"]["scenario_id"] == adjustment["scenario_id"]

    doc_dir = batch_dir / adjustment["relative_path"]
    doc_manifest = json.loads((doc_dir / "manifest.json").read_text(encoding="utf-8"))
    assert doc_manifest["dataset_id"] == batch_dir.name
    assert doc_manifest["scenario_snapshot_artifact"] == "adjusted_state.json"
    assert (doc_dir / "adjusted_state.json").is_file()
    canonical = json.loads((doc_dir / "canonical.json").read_text(encoding="utf-8"))
    expected = canonical["metadata"]["scenario_expected"]
    assert expected["final_total"] == str(
        int(expected["original_total"]) + int(expected["adjustment_delta"])
    )
    scenario_xml_name = doc_manifest["xml_artifact"]
    scenario_xml = ET.parse(doc_dir / scenario_xml_name).getroot()
    assert scenario_xml.tag == "SyntheticAdjustmentScenario"
    assert scenario_xml.findtext("ScenarioId") == adjustment["scenario_id"]
    assert scenario_xml.find("Root/SyntheticTaxDocument") is not None
    assert scenario_xml.find("Adjusted/SyntheticTaxDocument") is not None
    adjusted_total = scenario_xml.findtext("Adjusted/SyntheticTaxDocument/Totals/grand_total")
    assert adjusted_total == expected["final_total"]
    assert (doc_dir / f"{adjustment['folder_name']}.pdf").is_file()
    assert (doc_dir / "adjusted_state.pdf").is_file()
    assert any((doc_dir / "images").glob("adjustment_invoice*_page-001.png"))
    root_dir = batch_dir / original["relative_path"]
    root_manifest = json.loads((root_dir / "manifest.json").read_text(encoding="utf-8"))
    assert root_manifest["xml_artifact"] == f"{original['folder_name']}.xml"
    assert root_manifest["document_id"] == original["document_id"]
    assert root_manifest["folder_name"] == original["folder_name"]
    assert doc_manifest["folder_name"] == adjustment["folder_name"]
    assert original["folder_name"].startswith("tax_invoice")
    assert adjustment["folder_name"].startswith("adjustment_invoice")
    assert (root_dir / f"{original['folder_name']}.pdf").is_file()
    assert (root_dir / f"{original['folder_name']}.xml").is_file()
    assert any((root_dir / "images").glob("tax_invoice*_page-001.png"))
    assert (batch_dir / "dataset_index.json").is_file()
    assert archive.is_file()
    assert archive.with_name(archive.stem + "-upload.zip").is_file()
    with zipfile.ZipFile(archive) as full_zip:
        full_names = set(full_zip.namelist())
    original_manifest_path = "dataset/documents/" + original["folder_name"] + "/manifest.json"
    adjustment_manifest_path = "dataset/documents/" + adjustment["folder_name"] + "/manifest.json"
    assert original_manifest_path in full_names
    assert adjustment_manifest_path in full_names
    with zipfile.ZipFile(archive.with_name(archive.stem + "-upload.zip")) as upload_zip:
        upload_names = set(upload_zip.namelist())
    assert any(name.startswith("documents/" + original["folder_name"] + "/") for name in upload_names)
    assert any(name.startswith("documents/" + adjustment["folder_name"] + "/") for name in upload_names)


def test_adjustment_scenario_supports_sales_invoice_as_original(tmp_path, monkeypatch):
    from dataset_generator import batch_generator

    monkeypatch.setattr(batch_generator, "OUTPUT_ROOT", tmp_path)
    archive = batch_generator.create_batch(
        company={
            "id": "company-sales-test",
            "name": "Test",
            "legal_name": "TEST COMPANY",
            "tax_code": "9901111222",
            "address": "Synthetic address",
        },
        document_types=["adjustment_invoice"],
        direction="incoming",
        count_per_type=1,
        seed=44,
        include_negative=False,
        allow_unverified=True,
        adjustment_original_type="sales_invoice",
    )
    batch_dir = tmp_path / "company-sales-test" / archive.stem
    manifest = json.loads((batch_dir / "batch_manifest.json").read_text(encoding="utf-8"))
    original = next(item for item in manifest["documents"] if item.get("scenario_role") == "original")
    adjustment = next(item for item in manifest["documents"] if item["document_type"] == "adjustment_invoice")

    assert original["document_type"] == "sales_invoice"
    assert original["folder_name"].startswith("sales_invoice")
    assert adjustment["related_document_id"] == original["document_id"]
    assert manifest["adjustment_original_type"] == "sales_invoice"

    adjustment_dir = batch_dir / adjustment["relative_path"]
    canonical = json.loads((adjustment_dir / "canonical.json").read_text(encoding="utf-8"))
    assert canonical["metadata"]["root_invoice_type"] == "sales_invoice"
    assert "vat_amount" not in canonical["metadata"]
    assert canonical["title"] == "HÓA ĐƠN BÁN HÀNG ĐIỀU CHỈNH"

    adjustment_manifest = json.loads((adjustment_dir / "manifest.json").read_text(encoding="utf-8"))
    xml_root = ET.parse(adjustment_dir / adjustment_manifest["xml_artifact"]).getroot()
    root_doc = xml_root.find("Root/SyntheticTaxDocument")
    adjusted_doc = xml_root.find("Adjusted/SyntheticTaxDocument")
    assert root_doc.findtext("DocumentType") == "sales_invoice"
    assert adjusted_doc.findtext("DocumentType") == "sales_invoice"
    expected = canonical["metadata"]["scenario_expected"]
    assert expected["final_total"] == str(
        int(expected["original_total"]) + int(expected["adjustment_delta"])
    )


def test_replacement_scenario_is_not_additive(tmp_path, monkeypatch):
    from dataset_generator import batch_generator

    monkeypatch.setattr(batch_generator, "OUTPUT_ROOT", tmp_path)
    archive = batch_generator.create_batch(
        company={
            "id": "company-test",
            "name": "Test",
            "legal_name": "TEST COMPANY",
            "tax_code": "9901111222",
            "address": "Synthetic address",
        },
        document_types=["replacement_invoice"],
        direction="outgoing",
        count_per_type=1,
        seed=43,
        include_negative=False,
        allow_unverified=True,
    )
    batch_dir = tmp_path / "company-test" / archive.stem
    manifest = json.loads((batch_dir / "batch_manifest.json").read_text(encoding="utf-8"))
    replacement = next(
        item for item in manifest["documents"]
        if item["document_type"] == "replacement_invoice"
    )
    canonical = json.loads(
        (batch_dir / replacement["relative_path"] / "canonical.json").read_text(encoding="utf-8")
    )
    expected = canonical["metadata"]["scenario_expected"]
    assert expected["rule"] == "replacement_supersedes_original_not_additive"
    assert expected["final_total"] == expected["replacement_total"]



def test_short_filename_pattern_and_shared_adjustment_code():
    root_name = _short_document_base("adjustment_invoice", 7, "root")
    adjusted_name = _short_document_base("adjustment_invoice", 7, "adjusted")
    assert root_name == "adjustment_invoice007"
    assert adjusted_name == "adjustment_invoice007"
    assert _short_document_base("vat_invoice", 42) == "tax_invoice042"
    assert _short_document_base("replacement_invoice", 999) == "replacement_invoice999"

def test_combined_adjustment_xml_has_root_and_adjusted_nodes():
    root_doc = {
        "document_id": "root-1",
        "document_type": "vat_invoice",
        "issue_date": "2026-11-25",
        "seller": {"name": "Seller"},
        "buyer": {"name": "Buyer"},
        "lines": [],
        "totals": {"grand_total": "1000"},
    }
    adjusted_doc = {
        "document_id": "adjusted-1",
        "document_type": "adjustment_invoice",
        "issue_date": "2026-11-25",
        "issuer_name": "Seller",
        "recipient_name": "Buyer",
        "items": [],
        "total_amount": "100",
    }
    root = ET.fromstring(
        adjustment_scenario_to_xml(root_doc, adjusted_doc, "scenario-1")
    )
    assert root.findtext("ScenarioId") == "scenario-1"
    assert root.find("Root/SyntheticTaxDocument/DocumentId").text == "root-1"
    assert root.find("Adjusted/SyntheticTaxDocument/DocumentId").text == "adjusted-1"


def test_document_folder_collision_allocates_new_three_digit_code(tmp_path, monkeypatch):
    from dataset_generator import batch_generator

    documents_dir = tmp_path / "documents"
    documents_dir.mkdir()
    monkeypatch.setattr(batch_generator.secrets, "randbelow", lambda upper: 99)
    first = batch_generator._allocate_document_dir(documents_dir, "vat_invoice", 27)
    second = batch_generator._allocate_document_dir(documents_dir, "vat_invoice", 27)

    assert first.name == "tax_invoice027"
    assert second.name == "tax_invoice100"
    assert len(second.name) == len("tax_invoice") + 3



def test_extended_invoice_pdfs_show_series_and_invoice_number(tmp_path):
    import fitz

    from dataset_generator.extended_docs import (
        create_extended_document,
        render_extended_pdf,
    )

    for document_type in (
        "sales_invoice",
        "adjustment_invoice",
        "replacement_invoice",
    ):
        document = create_extended_document(document_type, seed=233)
        pdf_path = tmp_path / f"{document_type}.pdf"
        render_extended_pdf(document, pdf_path)

        with fitz.open(pdf_path) as pdf:
            extracted_text = "\n".join(page.get_text() for page in pdf)

        assert f"Mẫu số: {document.metadata['form_number']}" in extracted_text
        assert f"Ký hiệu: {document.metadata['series']}" in extracted_text
        assert f"Số hóa đơn: {document.metadata['invoice_number']}" in extracted_text
        assert f"Số tham chiếu: {document.reference_code}" in extracted_text
