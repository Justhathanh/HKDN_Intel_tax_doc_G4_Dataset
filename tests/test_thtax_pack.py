import csv
import hashlib
import json
import zipfile
from pathlib import Path
import pymupdf
import xml.etree.ElementTree as ET

from dataset_generator.thtax_pack import build_pack, validate_pack


COMPANY = {
    "id": "t",
    "legal_name": "CÔNG TY THỬ (GIẢ LẬP)",
    "tax_code": "9911112222",
    "address": "Số 1",
}


def read_expected(pack_dir):
    with (pack_dir / "expected.csv").open("r", newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def test_pack_has_complete_labels_and_upload_has_no_answers(tmp_path):
    out = build_pack(COMPANY, tmp_path, count=2, seed=7)
    rows = read_expected(out)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))

    assert len(rows) == manifest["sample_count"]
    assert len({row["sample_id"] for row in rows}) == len(rows)
    assert manifest["input_contract"] == {
        "extensions": ["pdf", "jpg", "jpeg", "png", "xml"],
        "max_file_bytes": 20 * 1024 * 1024,
        "max_pdf_pages": 30,
        "xml_mapping_version": "tct-hdon-v1",
        "xml_schema_legally_verified": False,
    }
    assert {row["file"] for row in rows} == set(manifest["files"])
    assert all((out / "files" / row["file"]).is_file() for row in rows)

    invoice_dir = out / "files" / "documents/vat-incoming-001"
    assert {path.name for path in invoice_dir.iterdir()} == {
        "vat-incoming-001.xml", "vat-incoming-001.pdf",
        "vat-incoming-001-layout-b.pdf", "vat-incoming-001_scan.pdf",
        "vat-incoming-001.png", "vat-incoming-001.jpg",
    }
    modality_rows = [row for row in rows if row["file"].startswith("documents/vat-incoming-001/")]
    modality_truth = [json.loads(row["ground_truth_json"]) for row in modality_rows]
    shared_fields = set.intersection(*(set(item) for item in modality_truth))
    assert all(
        all(item[field] == modality_truth[0][field] for field in shared_fields)
        for item in modality_truth
    )
    assert (out / "files" / "boundary/size-20MiB.pdf").stat().st_size == 20 * 1024 * 1024
    assert (out / "files" / "unsafe/over-20MiB.pdf").stat().st_size == 20 * 1024 * 1024 + 1
    with pymupdf.open(out / "files" / "boundary/pages-30.pdf") as boundary_pdf:
        assert boundary_pdf.page_count == 30
    with pymupdf.open(out / "files" / "documents/vat-multi-page-001/vat-multi-page-001.pdf") as multi_pdf:
        assert 2 <= multi_pdf.page_count <= 30
        page_texts = [page.get_text() for page in multi_pdf]
        assert len(set(page_texts)) == len(page_texts)
    with pymupdf.open(out / "files" / "boundary/size-20MiB.pdf") as actual_limit:
        assert actual_limit.page_count > 0 and "HÓA ĐƠN" in actual_limit[0].get_text().upper()
    assert next(row for row in rows if row["file"] == "boundary/pages-30.pdf")["expected"] == "accept_limit_only"
    with pymupdf.open(out / "files" / "unsafe/31-pages.pdf") as overlong_pdf:
        assert overlong_pdf.page_count == 31
    unsafe_rows = {
        row["file"]: row["expected_error"]
        for row in rows
        if row["case"] == "unsafe"
    }
    assert unsafe_rows == {
        "unsafe/xxe.xml": "unsafe_xml",
        "unsafe/malformed.xml": "corrupt_file",
        "unsafe/empty.pdf": "empty_file",
        "unsafe/fake.pdf": "corrupt_file",
        "unsafe/password.pdf": "password_protected",
        "unsafe/31-pages.pdf": "too_many_pages",
        "unsafe/over-20MiB.pdf": "file_too_large",
    }

    first = next(row for row in rows if row["case"] == "xml")
    root = ET.parse(out / "files" / first["file"]).getroot()
    expected = json.loads(first["ground_truth_json"])
    assert root.tag == "HDon"
    assert root.findtext("DLHDon/TTChung/SHDon") == expected["invoice_number"]
    assert expected["invoice_number"] == first["invoice_number"]
    assert "line_items_json" not in expected  # Current THTAX XML parser does not map invoice lines.

    pdf_sample = next(
        row for row in rows
        if row["case"] == "pdf_digital" and row["layout"] == "A"
    )
    pdf_ground_truth = json.loads(pdf_sample["ground_truth_json"])
    assert json.loads(pdf_ground_truth["line_items_json"])

    duplicate = next(row for row in rows if row["case"] == "duplicate")
    assert duplicate["expected_triage"] == "DUPLICATE"
    assert duplicate["duplicate_of"] == "documents/vat-incoming-001/vat-incoming-001.xml"

    invalid_rows = [row for row in rows if row["case"].startswith("business_invalid_")]
    assert {row["expected_error"] for row in invalid_rows} == {
        "invalid_tax_code",
        "invalid_vat_rate",
        "missing_buyer_name",
        "negative_qty",
    }
    assert all(row["scenario_id"] for row in invalid_rows)
    invalid_tax = next(row for row in invalid_rows if row["expected_error"] == "invalid_tax_code")
    expected_values = json.loads(invalid_tax["ground_truth_json"])
    observed_values = json.loads(invalid_tax["observed_values_json"])
    intentional_errors = json.loads(invalid_tax["intentional_errors_json"])
    assert expected_values["seller_tax_id"] != observed_values["seller_tax_id"]
    assert "seller_tax_id" in intentional_errors

    report = validate_pack(out)
    saved_report = json.loads((out / "validation_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "passed"
    assert saved_report["status"] == "passed"
    assert saved_report["checks_failed"] == 0

    upload = tmp_path / f"{out.name}-upload.zip"
    with zipfile.ZipFile(upload) as archive:
        names = set(archive.namelist())
        upload_manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        expected_upload_paths = {item["input_path"] for item in upload_manifest["samples"]}
        assert names == expected_upload_paths | {"manifest.json"}
        assert all(path.startswith("inputs/") and len(Path(path).parts) == 3 for path in expected_upload_paths)
        document_ids = {item["document_id"] for item in upload_manifest["samples"]}
        assert not any(document_id.startswith("DOC-") for document_id in document_ids)
        invoice_xml_row = next(
            row for row in rows
            if row["file"] == "documents/vat-incoming-001/vat-incoming-001.xml"
        )
        invoice_id = next(
            item["document_id"] for item in upload_manifest["samples"]
            if item["sample_id"] == invoice_xml_row["sample_id"]
        )
        assert invoice_id.startswith("tax_invoice") and invoice_id[-3:].isdigit()
        assert len(invoice_id) == len("tax_invoice") + 3
        assert any(document_id.startswith("mixed") and document_id[5:].isdigit() for document_id in document_ids)
        row_by_sample_id = {row["sample_id"]: row for row in rows}
        for item in upload_manifest["samples"]:
            source_row = row_by_sample_id[item["sample_id"]]
            case = source_row.get("case", "")
            parent = Path(item["input_path"]).parts[1]

            if case == "unknown":
                assert parent == "unknown_documents"
            elif case.startswith("business_invalid_") or case == "unsafe":
                assert parent == "Invalid"
            else:
                assert parent == item["document_id"]

        invalid_uploads = [
            path for path in expected_upload_paths
            if path.startswith("inputs/Invalid/")
        ]
        unknown_uploads = [
            path for path in expected_upload_paths
            if path.startswith("inputs/unknown_documents/")
        ]
        assert all(len(Path(path).parts) == 3 for path in invalid_uploads)
        assert all(len(Path(path).parts) == 3 for path in unknown_uploads)
        assert all(
            Path(item["input_path"]).stem in {
                item["document_id"],
                f"{item['document_id']}_scan",
                f"{item['document_id']}-layout-b",
            }
            for item in upload_manifest["samples"]
        )
        invoice_paths = [
            path for path in expected_upload_paths
            if path.startswith(f"inputs/{invoice_id}/")
        ]
        assert {Path(path).name for path in invoice_paths} == {
            f"{invoice_id}.xml", f"{invoice_id}.pdf",
            f"{invoice_id}_scan.pdf", f"{invoice_id}.png",
            f"{invoice_id}.jpg", f"{invoice_id}-layout-b.pdf",
        }
        layout_b_path = f"inputs/{invoice_id}/{invoice_id}-layout-b.pdf"
        assert layout_b_path in expected_upload_paths
        assert len({Path(path).parent for path in invoice_paths}) == 1
        assert layout_b_path in names
        assert len({Path(path).parent for path in expected_upload_paths if path.startswith(f"inputs/{invoice_id}/")}) == 1
        assert upload_manifest["dataset_id"] == out.name
        assert len(upload_manifest["samples"]) == len(rows)
        duplicate_sample = next(
            item for item in upload_manifest["samples"]
            if item["sample_id"] == duplicate["sample_id"]
        )
        source_sample = next(
            item for item in upload_manifest["samples"]
            if item["sample_id"] == invoice_xml_row["sample_id"]
        )
        assert duplicate_sample["duplicate_of_sample_id"] == source_sample["sample_id"]
        pair_group = next(
            item for item in upload_manifest["related_groups"]
            if item["scenario_id"] == "PAIR-001"
        )
        assert len(pair_group["artifacts"]) == 2
        assert "expected.csv" not in names
        assert "validation_report.json" not in names
        assert not any(name.endswith("ground_truth.json") for name in names)
        assert not any(name.endswith("canonical.json") for name in names)
        assert all(name.startswith("inputs/") or name == "manifest.json" for name in names)
        assert not any("business-invalid" in name or "unsafe" in name for name in names)
        assert set(upload_manifest) == {
            "schema_version", "dataset_id", "profile", "profile_version",
            "generator_version", "synthetic", "input_contract", "samples",
            "related_groups",
        }
        for sample in upload_manifest["samples"]:
            assert hashlib.sha256(archive.read(sample["input_path"])).hexdigest() == sample["sha256"]

    full_archive = out.with_suffix(".zip")
    with zipfile.ZipFile(full_archive) as archive:
        full_names = set(archive.namelist())
        assert "dataset/manifest.json" in full_names
        assert "dataset/dataset_index.csv" in full_names
        assert "dataset/validation_report.json" in full_names
        assert {
            "dataset/ground_truth/documents.json",
            "dataset/ground_truth/fields.json",
            "dataset/ground_truth/classification.json",
            "dataset/ground_truth/relationships.json",
            "dataset/ground_truth/pages.json",
        }.issubset(full_names)
        assert f"dataset/documents/{invoice_id}/{invoice_id}.xml" in full_names
        assert f"dataset/documents/{invoice_id}/{invoice_id}.pdf" in full_names
        assert f"dataset/documents/{invoice_id}/{invoice_id}.png" in full_names
        assert f"dataset/documents/{invoice_id}/{invoice_id}-layout-b.pdf" in full_names
        assert any(name.startswith("dataset/mixed/mixed") for name in full_names)
        assert "dataset/DUP/duplicated_001/duplicated_001.xml" in full_names
        assert "dataset/DUP/duplicated_001/relationship.json" in full_names
        duplicate_relationship = json.loads(
            archive.read("dataset/DUP/duplicated_001/relationship.json").decode("utf-8")
        )
        assert duplicate_relationship["group_id"] == "duplicated_001"
        duplicate_item = duplicate_relationship["duplicates"][0]
        assert duplicate_item["source_file"] == f"documents/{invoice_id}/{invoice_id}.xml"
        assert f"dataset/{duplicate_item['source_file']}" in full_names
        invalid_files = [name for name in full_names if name.startswith("dataset/Invalid/")]
        unknown_files = [name for name in full_names if name.startswith("dataset/unknown_documents/")]
        assert invalid_files and all(len(Path(name).parts) == 3 for name in invalid_files)
        assert unknown_files and all(len(Path(name).parts) == 3 for name in unknown_files)
        relationships_gt = json.loads(
            archive.read("dataset/ground_truth/relationships.json").decode("utf-8")
        )
        duplicate_gt = next(item for item in relationships_gt if item["type"] == "duplicate")
        assert duplicate_gt["source_file"] == duplicate_item["source_file"]
        assert not any(name.startswith("dataset/files/") for name in full_names)


def test_same_seed_reproduces_expected_values(tmp_path):
    out = build_pack(COMPANY, tmp_path, count=2, seed=17)
    first_expected = (out / "expected.csv").read_bytes()

    build_pack(COMPANY, tmp_path, count=2, seed=17)
    second_expected = (out / "expected.csv").read_bytes()

    assert first_expected == second_expected



def test_selected_core_types_export_pdf_png_jpg_xml_for_each_document(tmp_path):
    selected = [
        "sales_invoice", "adjustment_invoice", "replacement_invoice",
        "pit_withholding", "fee_receipt", "state_budget_payment", "tax_notice",
    ]
    out = build_pack(
        COMPANY,
        tmp_path,
        count=1,
        seed=29,
        selected_types=selected,
    )
    assert len(out.name) <= 64
    assert out.name.startswith(f"thtax-{COMPANY['id']}-s29-n1-")
    rows = read_expected(out)
    selected_rows = [row for row in rows if row["case"] == "selected_core"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["selected_document_types"] == selected
    assert manifest["input_contract"]["xml_mapping_version"] == "multi-profile-internal-v1"
    assert manifest["input_contract"]["xml_profiles"] == {
        **{type_key: "synthetic-tax-document-v1" for type_key in selected},
        "vat_invoice": "tct-hdon-v1",
    }
    assert {row["expected_document_type"] for row in selected_rows} == set(selected)
    for row in selected_rows:
        if row["file"].endswith(".xml"):
            assert row["expected"] == "reject_or_quarantine"
            assert row["expected_error"] == "xml_unsupported_variant"
            assert row["expected_triage"] == "IRRELEVANT"
            assert json.loads(row["ground_truth_json"]) == {}
        else:
            assert row["expected"] == "extract"
            assert row["expected_error"] == ""
            values = json.loads(row["ground_truth_json"])
            canonical = json.loads(row["canonical_json"])
            assert values["seller_tax_id"] != values["buyer_tax_id"]
            if row["expected_document_type"] == "state_budget_payment":
                assert canonical["metadata"]["taxpayer_tax_code"] == values["buyer_tax_id"] == COMPANY["tax_code"]
            if row["expected_document_type"] in {"adjustment_invoice", "replacement_invoice"}:
                assert int(values["net_total"]) + int(values["tax_total"]) == int(values["gross_total"])
            if row["expected_document_type"] == "pit_withholding":
                assert values["taxable_income"] == "35000000" and values["tax_withheld"] == "3500000"

    assert not any(
        row["file"].startswith("documents/vat-incoming-")
        or row["file"].startswith("documents/vat-outgoing-")
        for row in rows
    )
    assert not any(row["scenario_id"] == "PAIR-001" for row in rows)
    grouped = {}
    for row in selected_rows:
        grouped.setdefault(Path(row["file"]).parent.as_posix(), set()).add(
            Path(row["file"]).suffix.lower()
        )
    assert len(grouped) == len(selected) * 2  # incoming + outgoing
    assert all(formats == {".pdf", ".png", ".jpg", ".xml"} for formats in grouped.values())

    for folder, formats in grouped.items():
        folder_path = out / "files" / folder
        assert {path.suffix.lower() for path in folder_path.iterdir()} == formats
        pdf_path = next(folder_path.glob("*.pdf"))
        png_path = next(folder_path.glob("*.png"))
        jpg_path = next(folder_path.glob("*.jpg"))
        xml_path = next(folder_path.glob("*.xml"))
        assert pdf_path.stat().st_size > 0
        assert png_path.stat().st_size > 0
        assert jpg_path.stat().st_size > 0
        assert png_path.read_bytes()[:8] == bytes.fromhex("89504e470d0a1a0a")
        assert jpg_path.read_bytes()[:2] == bytes.fromhex("ffd8")
        assert ET.parse(xml_path).getroot().tag == "SyntheticTaxDocument"

    with zipfile.ZipFile(out.with_suffix(".zip")) as archive:
        names = set(archive.namelist())
        full_documents = json.loads(
            archive.read("dataset/ground_truth/documents.json").decode("utf-8")
        )
        core_documents = [
            document for document in full_documents
            if document.get("document_type") in set(selected)
        ]
        assert len(core_documents) == len(selected) * 2
        relationship_catalog=json.loads(archive.read("dataset/ground_truth/relationships.json"))
        invoice_relationships=[r for r in relationship_catalog if r["type"] in ("adjustment_invoice","replacement_invoice")]
        assert len(invoice_relationships)==4
        for relation in invoice_relationships:
            assert "dataset/"+relation["source_file"] in names
            target=json.loads(archive.read(f"dataset/documents/{relation['document_id']}/canonical.json"))
            source=json.loads(archive.read(f"dataset/documents/{relation['source_document_id']}/canonical.json"))
            assert target["metadata"]["references_document_id"] == source["document_id"]
            assert target["metadata"]["reference_invoice_number"] == source["invoice_number"]
            assert target["metadata"]["reference_series"] == source["series"]
            assert target["metadata"]["reference_issue_date"] == source["issue_date"]
            assert target["issuer_tax_code"] == source["seller"]["tax_code"]
            assert target["recipient_tax_code"] == source["buyer"]["tax_code"]

        for document in core_documents:
            paths = document["artifacts"]
            assert {Path(path).suffix.lower() for path in paths} == {".pdf", ".png", ".jpg", ".xml"}
            assert all(f"dataset/{path}" in names for path in paths)

    with zipfile.ZipFile(tmp_path / f"{out.name}-upload.zip") as archive:
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        selected_uploads = [
            item for item in manifest["samples"]
            if item["sample_id"] in {row["sample_id"] for row in selected_rows}
        ]
        assert len(selected_uploads) == len(selected) * 2 * 4
        assert all(item["input_path"].startswith("inputs/Invalid/") == item["input_path"].endswith(".xml") for item in selected_uploads)

        assert all(
            Path(item["input_path"]).suffix.lower() in {".pdf", ".png", ".jpg", ".xml"}
            for item in selected_uploads
        )


def test_pad_pdf_limit_preserves_startxref_line_and_eof():
    from dataset_generator.thtax_pack import pad_pdf_for_limit
    with pymupdf.open() as doc:
        doc.new_page().insert_text((35, 35), "Synthetic boundary test")
        data = doc.tobytes()
    padded = pad_pdf_for_limit(data, 20971520)
    assert len(padded) == 20971520
    assert padded[padded.rfind(b"startxref") - 1:padded.rfind(b"startxref")] == b"\n"
    assert padded.endswith(data[data.rfind(b"startxref"):])
    with pymupdf.open(stream=padded, filetype="pdf") as pdf:
        assert "Synthetic boundary test" in pdf[0].get_text()
