import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
import pymupdf
import pytest
import xml.etree.ElementTree as ET

from dataset_generator.exporters import write_bundle, write_corrupted_bundle
from dataset_generator.factory import create_sample_invoice, mutate_invoice
from dataset_generator.model import InvoiceLine
from dataset_generator.registry import DOCUMENT_TYPE_REGISTRY, get_document_type
from dataset_generator.validation import validate_invoice


def test_seed_is_deterministic():
    a = create_sample_invoice(7)
    b = create_sample_invoice(7)
    assert a.to_dict() == b.to_dict()


def test_totals_are_consistent():
    invoice = create_sample_invoice(10)
    assert invoice.grand_total == invoice.subtotal + invoice.vat_total
    assert validate_invoice(invoice) == []


def test_export_multiformat_bundle(tmp_path: Path):
    invoice = create_sample_invoice(15, scenario="valid")
    out_dir = tmp_path / invoice.document_id
    write_bundle(invoice, out_dir)

    expected_files = [
        "canonical.json",
        "invoice.pdf",
        "invoice_scan.pdf",
        "images/page-001.png",
        "images/page-001_blur.jpg",
        "ground_truth.json",
        "manifest.json",
    ]
    for fname in expected_files:
        assert (out_dir / fname).exists(), f"Missing {fname}"

    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["validation_status"] == "valid_synthetic"
    assert "invoice_scan.pdf" in manifest["artifacts"]


def test_negative_and_corrupted_cases(tmp_path: Path):
    bad_inv = create_sample_invoice(1001, scenario="invalid_business")
    errors = validate_invoice(bad_inv)
    assert len(errors) > 0

    corrupt_dir = tmp_path / "corrupted"
    write_corrupted_bundle(corrupt_dir, "empty_pdf")
    assert (corrupt_dir / "corrupted_empty.pdf").stat().st_size == 0


def test_g4t80_registry_9_types_and_statuses():
    expected_keys = {
        "vat_invoice",
        "sales_invoice",
        "adjustment_invoice",
        "replacement_invoice",
        "state_budget_payment",
        "tax_notice",
        "fee_receipt",
        "pit_withholding",
        "non_tax_document",
    }
    assert expected_keys.issubset(set(DOCUMENT_TYPE_REGISTRY.keys()))
    assert get_document_type("vat_invoice").status == "supported"
    assert get_document_type("vat_invoice").in_mvp is True

    core_types = expected_keys - {"vat_invoice", "non_tax_document"}
    for key in core_types:
        spec = get_document_type(key)
        assert spec.status == "supported"
        assert spec.in_mvp is True

    non_tax = get_document_type("non_tax_document")
    assert non_tax.status == "planned"
    assert non_tax.in_mvp is False

    with pytest.raises(KeyError):
        get_document_type("unknown_doc_type")


def test_g4t81_decimal_rounding_and_metadata_separation():
    line = InvoiceLine(
        name="Dịch vụ test làm tròn",
        unit="Gói",
        quantity=Decimal("1.5"),
        unit_price=Decimal("333333"),
        vat_rate=Decimal("8"),
    )
    assert line.amount == Decimal("500000")
    assert line.vat_amount == Decimal("40000")

    inv = create_sample_invoice(seed=42, scenario="valid")
    legal_dict = inv.to_legal_dict()
    assert "document_id" not in legal_dict
    assert "thtax_core_contract_version" not in legal_dict


@pytest.mark.parametrize(
    "error_kind",
    [
        "missing_buyer_name",
        "invalid_tax_code",
        "negative_qty",
        "duplicate_reference",
        "non_tax_document",
    ],
)
def test_g4t82_all_5_mutation_cases(error_kind):
    base_inv = create_sample_invoice(seed=42, scenario="valid")
    seen_refs = {(base_inv.series, base_inv.invoice_number)}

    mutated = mutate_invoice(base_inv, seed=1042, error_kind=error_kind)
    assert base_inv.buyer.name != ""  

    if error_kind == "duplicate_reference":
        mutated.series = base_inv.series
        mutated.invoice_number = base_inv.invoice_number

    errors = validate_invoice(mutated, seen_references=seen_refs)
    assert len(errors) > 0


def test_g4t83_cli_validation_and_zip_output(tmp_path: Path):
    res_core = subprocess.run(
        [
            sys.executable,
            "-m",
            "dataset_generator.cli",
            "--document-type",
            "sales_invoice",
            "--count",
            "1",
            "--seed",
            "77",
            "--name",
            "sales-invoice-core",
            "--output",
            str(tmp_path),
            "--zip",
        ],
        capture_output=True,
        text=True,
    )
    assert res_core.returncode == 0, res_core.stderr
    sales_dir = tmp_path / "sales-invoice-core"
    assert (tmp_path / "sales-invoice-core.zip").is_file()
    sales_documents = sales_dir / "documents"
    sales_bundle = next(sales_documents.iterdir())
    assert (sales_bundle / "canonical.json").is_file()
    assert (sales_bundle / "ground_truth.json").is_file()
    assert (sales_bundle / "document.pdf").is_file()
    assert (sales_bundle / "sales_invoice.xml").is_file()

    res_ok = subprocess.run(
        [
            sys.executable,
            "-m",
            "dataset_generator.cli",
            "--document-type",
            "vat_invoice",
            "--count",
            "1",
            "--seed",
            "78",
            "--name",
            "vat-invoice-core",
            "--output",
            str(tmp_path),
            "--zip",
        ],
        capture_output=True,
        text=True,
    )
    assert res_ok.returncode == 0, res_ok.stderr
    vat_dir = tmp_path / "vat-invoice-core"
    assert (tmp_path / "vat-invoice-core.zip").is_file()
    vat_bundles = list((vat_dir / "documents").glob("*/canonical.json"))
    assert len(vat_bundles) == 1
    vat_bundle = vat_bundles[0].parent
    assert (vat_bundle / "vat_invoice.xml").is_file()



def test_cli_all_exports_eight_core_types_to_document_folders_and_zip(tmp_path: Path):
    import zipfile

    result = subprocess.run(
        [
            sys.executable, "-m", "dataset_generator.cli",
            "--document-type", "all",
            "--count", "1",
            "--seed", "20261230",
            "--name", "all-core",
            "--output", str(tmp_path),
            "--zip",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    batch_dir = tmp_path / "all-core"
    documents_dir = batch_dir / "documents"
    canonical_paths = list(documents_dir.rglob("canonical.json"))
    canonical = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in canonical_paths
    ]
    core_types = {
        "vat_invoice", "sales_invoice", "adjustment_invoice",
        "replacement_invoice", "state_budget_payment", "tax_notice",
        "fee_receipt", "pit_withholding",
    }
    assert core_types.issubset({doc["document_type"] for doc in canonical})
    assert len(canonical_paths) == len({doc["document_id"] for doc in canonical})

    for canonical_path in canonical_paths:
        folder = canonical_path.parent
        primary_pdfs = [
            item for item in folder.glob("*.pdf")
            if not item.name.endswith("_scan.pdf")
            and item.name != "adjusted_state.pdf"
        ]
        assert primary_pdfs
        assert (folder / "ground_truth.json").is_file()
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        xml_artifact = manifest["xml_artifact"]
        assert (folder / xml_artifact).is_file()

    zip_path = tmp_path / "all-core.zip"
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        assert any(name.startswith("documents/") for name in names)
        assert any(name.endswith("vat_invoice.xml") for name in names)
        assert any(name.endswith("adjustment_invoice_scenario.xml") for name in names)
        assert any(name.endswith("replacement_invoice_scenario.xml") for name in names)
        assert any(name.endswith("ground_truth.json") for name in names)


@pytest.mark.parametrize("document_type", ["adjustment_invoice", "replacement_invoice"])
def test_cli_scenario_types_generate_real_source_and_relationship_xml(tmp_path: Path, document_type: str):
    from dataset_generator.cli import _write_extended_cli_sample

    batch_dir = tmp_path / document_type
    batch_dir.mkdir()
    _write_extended_cli_sample(document_type, seed=20261230, batch_dir=batch_dir)

    bundles = []
    for canonical_path in batch_dir.rglob("canonical.json"):
        canonical = json.loads(canonical_path.read_text(encoding="utf-8"))
        bundles.append((canonical, canonical_path.parent))

    source = next(
        (canonical, folder) for canonical, folder in bundles
        if canonical["document_type"] == "vat_invoice"
    )
    dependent = next(
        (canonical, folder) for canonical, folder in bundles
        if canonical["document_type"] == document_type
    )
    source_canonical, source_dir = source
    dependent_canonical, dependent_dir = dependent
    metadata = dependent_canonical["metadata"]

    assert metadata["references_document_id"] == source_canonical["document_id"]
    assert metadata["reference_series"] == source_canonical["series"]
    assert metadata["reference_invoice_number"] == source_canonical["invoice_number"]
    assert metadata["reference_issue_date"] == source_canonical["issue_date"]
    assert metadata["reference_issue_date"] < dependent_canonical["issue_date"]

    dependent_manifest = json.loads(
        (dependent_dir / "manifest.json").read_text(encoding="utf-8")
    )
    scenario_xml = ET.parse(
        dependent_dir / dependent_manifest["xml_artifact"]
    ).getroot()
    assert scenario_xml.tag == "SyntheticAdjustmentScenario"
    assert scenario_xml.findtext("ScenarioId") == metadata["scenario_id"]
    assert scenario_xml.findtext("ScenarioType") == document_type
    assert scenario_xml.find("Root/SyntheticTaxDocument/DocumentId").text == source_canonical["document_id"]
    expected_adjusted_id = (
        f"{source_canonical['document_id']}-adjusted"
        if document_type == "adjustment_invoice"
        else dependent_canonical["document_id"]
    )
    assert scenario_xml.find("Adjusted/SyntheticTaxDocument/DocumentId").text == expected_adjusted_id
    assert (source_dir / "canonical.json").is_file()
    assert (source_dir / "source_invoice.xml").is_file()

    if document_type == "adjustment_invoice":
        assert (dependent_dir / "adjusted_state.json").is_file()
        assert (dependent_dir / "adjusted_state.pdf").is_file()
    else:
        expected = metadata["scenario_expected"]
        assert expected["final_total"] == expected["replacement_total"]
        assert expected["rule"] == "replacement_supersedes_original_not_additive"

def test_g4t84_pdf_watermark_and_text_layer(tmp_path: Path):
    inv = create_sample_invoice(seed=42, scenario="valid")
    out_dir = tmp_path / inv.document_id
    write_bundle(inv, out_dir)

    with pymupdf.open(out_dir / "invoice.pdf") as doc:
        full_text = "\n".join(page.get_text() for page in doc)

    assert "DỮ LIỆU GIẢ LẬP - KHÔNG CÓ GIÁ TRỊ PHÁP LÝ" in full_text
    assert inv.invoice_number in full_text
    assert inv.document_id not in full_text