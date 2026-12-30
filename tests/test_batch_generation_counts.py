import json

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
