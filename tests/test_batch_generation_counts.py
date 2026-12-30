import json
import zipfile

import pytest

from dataset_generator import batch_generator


COMPANY = {
    "id": "per-type-count-test",
    "name": "Công ty kiểm thử",
    "legal_name": "CÔNG TY KIỂM THỬ (GIẢ LẬP)",
    "tax_code": "9912345678",
    "industry": "Software",
    "address": "Địa chỉ giả lập",
}


def test_create_batch_uses_independent_counts_per_document_type(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_generator, "OUTPUT_ROOT", tmp_path)

    archive = batch_generator.create_batch(
        company=COMPANY,
        document_types=["vat_invoice", "tax_notice"],
        direction="incoming",
        count_per_type=2,
        seed=20261230,
        include_negative=False,
        allow_unverified=True,
        counts_by_type={"vat_invoice": 1, "tax_notice": 2},
    )

    batch_dir = archive.with_suffix("")
    manifest = json.loads((batch_dir / "batch_manifest.json").read_text(encoding="utf-8"))

    assert manifest["requested_count_by_type"] == {
        "vat_invoice": 1,
        "tax_notice": 2,
    }
    assert manifest["valid_count_by_type"]["vat_invoice"] == 1
    assert manifest["valid_count_by_type"]["tax_notice"] == 2
    assert manifest["valid_count"] == 3


def test_create_batch_rejects_incomplete_per_type_count_map(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_generator, "OUTPUT_ROOT", tmp_path)

    with pytest.raises(ValueError, match="exactly the selected document types"):
        batch_generator.create_batch(
            company=COMPANY,
            document_types=["vat_invoice", "tax_notice"],
            direction="incoming",
            count_per_type=1,
            seed=42,
            include_negative=False,
            allow_unverified=True,
            counts_by_type={"vat_invoice": 1},
        )



def test_document_folder_collision_gets_new_three_digit_code_not_suffix(tmp_path, monkeypatch):
    (tmp_path / "tax_invoice123").mkdir()
    monkeypatch.setattr(batch_generator.secrets, "randbelow", lambda upper: 455)

    folder = batch_generator._allocate_document_dir(
        tmp_path,
        document_type="vat_invoice",
        code=123,
    )

    assert folder.name == "tax_invoice456"
    assert "__" not in folder.name
    assert batch_generator._folder_filename_code(folder) == "456"


def test_short_document_names_use_semantic_type_and_three_digits():
    expected = {
        "vat_invoice": "tax_invoice067",
        "sales_invoice": "sales_invoice067",
        "adjustment_invoice": "adjustment_invoice067",
        "replacement_invoice": "replacement_invoice067",
        "pit_withholding": "pit_withholding067",
        "fee_receipt": "fee_receipt067",
        "state_budget_payment": "state_budget_payment067",
        "tax_notice": "tax_notice067",
    }
    for document_type, folder_name in expected.items():
        assert batch_generator._short_document_base(document_type, 67) == folder_name
    assert batch_generator._short_document_base(
        "vat_invoice", 67, role="invalid_tax_code"
    ) == "tax_invoice067"


def test_all_seven_non_vat_core_profiles_have_acceptance_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_generator, "OUTPUT_ROOT", tmp_path)
    selected = [
        "sales_invoice",
        "adjustment_invoice",
        "replacement_invoice",
        "pit_withholding",
        "fee_receipt",
        "state_budget_payment",
        "tax_notice",
    ]
    archive = batch_generator.create_batch(
        company=COMPANY,
        document_types=selected,
        direction="incoming",
        count_per_type=1,
        seed=20261231,
        include_negative=False,
        allow_unverified=True,
        counts_by_type={key: 1 for key in selected},
    )
    batch_dir = archive.with_suffix("")
    manifest = json.loads((batch_dir / "batch_manifest.json").read_text(encoding="utf-8"))
    assert all(manifest["valid_count_by_type"][key] == 1 for key in selected)

    by_type = {}
    for record in manifest["documents"]:
        by_type.setdefault(record["document_type"], []).append(record)

    expected_company_role = {
        "sales_invoice": "recipient",
        "adjustment_invoice": "recipient",
        "replacement_invoice": "recipient",
        "pit_withholding": "issuer",
        "fee_receipt": "recipient",
        "state_budget_payment": "recipient",
        "tax_notice": "recipient",
    }
    for document_type in selected:
        record = next(
            item for item in by_type[document_type]
            if item.get("scenario_role") != "original"
        )
        document_dir = batch_dir / record["relative_path"]
        canonical = json.loads((document_dir / "canonical.json").read_text(encoding="utf-8"))
        doc_manifest = json.loads((document_dir / "manifest.json").read_text(encoding="utf-8"))
        assert canonical["document_type"] == document_type
        assert canonical["synthetic"] is True
        assert canonical["schema_verified"] is False
        assert canonical[f"{expected_company_role[document_type]}_tax_code"] == COMPANY["tax_code"]
        assert any(
            path.is_file() and path.stat().st_size > 0
            for path in document_dir.glob("*.pdf")
            if not path.name.endswith("_scan.pdf")
        )
        xml_artifact = doc_manifest["xml_artifact"]
        assert (document_dir / xml_artifact).is_file()
        assert doc_manifest["xml_schema_verified"] is False
        assert (document_dir / "ground_truth.json").is_file()
        if document_type in {"adjustment_invoice", "replacement_invoice"}:
            assert record["related_document_id"]
            assert canonical["metadata"]["references_document_id"] == record["related_document_id"]

    with zipfile.ZipFile(archive) as full:
        names = set(full.namelist())
        assert "dataset/manifest.json" in names
        assert "dataset/validation_report.json" in names
        for document_type in selected:
            record = next(
                item for item in by_type[document_type]
                if item.get("scenario_role") != "original"
            )
            folder = record["folder_name"]
            assert f"dataset/documents/{folder}/{folder}.pdf" in names
            assert f"dataset/documents/{folder}/{folder}.xml" in names
            if document_type in {"adjustment_invoice", "replacement_invoice"}:
                assert f"dataset/documents/{folder}/relationship.json" in names
        validation = json.loads(full.read("dataset/validation_report.json").decode("utf-8"))
        assert validation["quality_status"] == "passed"
        assert validation["quality_checks_failed"] == 0
