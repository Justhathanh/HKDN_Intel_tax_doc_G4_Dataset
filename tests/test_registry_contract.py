from dataset_generator.extended_docs import create_extended_document
from dataset_generator.extended_validation import validate_extended_document
from dataset_generator.registry import DOCUMENT_TYPE_REGISTRY


EXTENDED_TYPES = (
    "sales_invoice",
    "adjustment_invoice",
    "replacement_invoice",
    "state_budget_payment",
    "tax_notice",
    "fee_receipt",
    "pit_withholding",
)


def test_every_extended_required_field_has_a_registry_mapping():
    for type_key in EXTENDED_TYPES:
        spec = DOCUMENT_TYPE_REGISTRY[type_key]
        missing = [
            field_name
            for field_name in spec.required_fields
            if not spec.model_paths_for(field_name)
        ]
        assert missing == [], f"{type_key} has unmapped required fields: {missing}"


def test_generated_extended_documents_satisfy_required_field_contracts():
    for index, type_key in enumerate(EXTENDED_TYPES, start=1):
        document = create_extended_document(type_key, seed=202600 + index)
        errors = validate_extended_document(document)
        assert errors == [], f"{type_key} failed required field validation: {errors}"



def test_all_seven_extended_profiles_are_supported_core_generator_contracts():
    for type_key in EXTENDED_TYPES:
        spec = DOCUMENT_TYPE_REGISTRY[type_key]
        assert spec.status == "supported"
        assert spec.in_mvp is True
        assert spec.legal_profile_id
        assert spec.legal_profile_status
        # Supported synthetic generation does not claim an official XML schema.
        assert spec.xml_schema_verified is False
        assert spec.signature_mode == "synthetic_placeholder_only"


def test_unmapped_required_field_is_rejected():
    spec = DOCUMENT_TYPE_REGISTRY["state_budget_payment"]
    assert "payment_date" not in spec.unmapped_required_fields
    assert "treasury_account" not in spec.unmapped_required_fields
    assert "payment_date" in spec.required_fields
    assert "treasury_account" in spec.required_fields


def test_missing_required_metadata_is_rejected():
    document = create_extended_document("tax_notice", seed=20261227)
    document.metadata.pop("content")
    errors = validate_extended_document(document)
    assert any("content" in error and "missing" in error for error in errors)
