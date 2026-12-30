"""Contract validation for supported synthetic document profiles.

The validator enforces internal field, identifier, arithmetic and relationship
consistency. It does not certify official tax XML, signatures or issuance.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .registry import get_document_type

EXTENDED_GENERATOR_TYPES = frozenset({
    "sales_invoice",
    "adjustment_invoice",
    "replacement_invoice",
    "state_budget_payment",
    "tax_notice",
    "fee_receipt",
    "pit_withholding",
})


def _decimal(value: Any) -> Decimal | None:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _required_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _required_value(value: Any) -> bool:
    if value is None or value == "":
        return False
    if isinstance(value, (list, tuple, dict, set)) and not value:
        return False
    return True


def _resolve_path(document: Any, path: str) -> Any:
    value = document
    for part in path.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        else:
            value = getattr(value, part, None)
        if value is None:
            return None
    return value


def _valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str) or len(value) != 10:
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def validate_extended_document(doc: Any) -> list[str]:
    """Validate the selected document's supported Core synthetic contract."""
    errors: list[str] = []
    document_id = getattr(doc, "document_id", None)
    if not _required_text(document_id):
        errors.append("document_id is required")

    document_type = getattr(doc, "document_type", None)
    if document_type not in EXTENDED_GENERATOR_TYPES:
        errors.append(f"unsupported extended document type: {document_type}")
        return errors

    spec = get_document_type(document_type)
    for field_name in ("title", "reference_code", "issuer_name", "recipient_name"):
        if not _required_text(getattr(doc, field_name, None)):
            errors.append(f"{field_name} is required")

    metadata = getattr(doc, "metadata", None)
    if not isinstance(metadata, dict):
        errors.append("metadata must be an object")
        metadata = {}

    # Every required registry field must resolve to concrete canonical data.
    for schema_field in spec.required_fields:
        paths = spec.model_paths_for(schema_field)
        if not paths:
            errors.append(f"{schema_field} has no generator mapping")
            continue
        for path in paths:
            value = _resolve_path(doc, path)
            if not _required_value(value):
                errors.append(
                    f"required schema field '{schema_field}' is missing ({path})"
                )

    issue_date = getattr(doc, "issue_date", None)
    if not _valid_iso_date(issue_date):
        errors.append("issue_date must use YYYY-MM-DD")

    total_amount = _decimal(getattr(doc, "total_amount", None))
    if total_amount is None:
        errors.append("total_amount must be a finite valid number")
    elif total_amount < 0:
        errors.append("total_amount cannot be negative")

    items = getattr(doc, "items", None)
    item_total = Decimal("0")
    items_valid = isinstance(items, list) and bool(items)
    if not items_valid:
        errors.append("at least one line item is required")
    else:
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(f"items[{index}] must be an object")
                items_valid = False
                continue
            for field_name in ("name", "unit"):
                if not _required_text(item.get(field_name)):
                    errors.append(f"items[{index}].{field_name} is required")

            amounts: dict[str, Decimal] = {}
            for field_name in ("quantity", "unit_price", "amount"):
                value = _decimal(item.get(field_name))
                if value is None:
                    errors.append(
                        f"items[{index}].{field_name} must be a finite valid number"
                    )
                    items_valid = False
                    continue
                amounts[field_name] = value

            quantity = amounts.get("quantity")
            unit_price = amounts.get("unit_price")
            amount = amounts.get("amount")
            if quantity is not None and quantity <= 0:
                errors.append(f"items[{index}].quantity must be positive")
            if unit_price is not None and unit_price < 0:
                errors.append(f"items[{index}].unit_price cannot be negative")
            if amount is not None:
                if amount < 0:
                    errors.append(f"items[{index}].amount cannot be negative")
                item_total += amount
            if quantity is not None and unit_price is not None and amount is not None:
                calculated = (quantity * unit_price).quantize(Decimal("1"))
                if calculated != amount:
                    errors.append(
                        f"items[{index}].amount does not match quantity × unit_price"
                    )

    # Cross-field total validation is type-aware. PIT documents report tax
    # withheld as the payable total, and line items represent that same tax.
    if items_valid and total_amount is not None and document_type != "adjustment_invoice":
        if "vat_amount" in metadata:
            subtotal = _decimal(metadata.get("subtotal"))
            vat_amount = _decimal(metadata.get("vat_amount"))
            if subtotal is None or vat_amount is None:
                errors.append("subtotal and vat_amount must be finite valid numbers")
            else:
                if subtotal < 0 or vat_amount < 0:
                    errors.append("subtotal and vat_amount cannot be negative")
                if item_total != subtotal:
                    errors.append("line_items total does not match subtotal")
                if subtotal + vat_amount != total_amount:
                    errors.append("subtotal + vat_amount does not match total_amount")
        elif "subtotal" in metadata:
            subtotal = _decimal(metadata.get("subtotal"))
            if subtotal is None:
                errors.append("subtotal must be a finite valid number")
            else:
                if subtotal < 0:
                    errors.append("subtotal cannot be negative")
                if item_total != subtotal:
                    errors.append("line_items total does not match subtotal")
                if subtotal != total_amount:
                    errors.append("subtotal does not match total_amount")
        elif item_total != total_amount:
            errors.append("line_items total does not match total_amount")

    # Invoice identity and scenario contracts.
    if document_type in {
        "sales_invoice",
        "adjustment_invoice",
        "replacement_invoice",
    }:
        invoice_number = metadata.get("invoice_number")
        if invoice_number is not None and (
            not isinstance(invoice_number, str)
            or not invoice_number.isdigit()
            or len(invoice_number) > 8
        ):
            errors.append("invoice_number must contain 1 to 8 digits")

    if document_type == "sales_invoice":
        if metadata.get("form_number") != "02/BH":
            errors.append("sales_invoice template_code must be 02/BH")
        if metadata.get("tax_method") != "Trực tiếp trên doanh thu":
            errors.append("sales_invoice tax_method must be direct method")
        if not _required_text(metadata.get("series")):
            errors.append("sales_invoice series is required")

    if document_type in {"adjustment_invoice", "replacement_invoice"}:
        for name in (
            "reference_series",
            "reference_invoice_number",
            "references_document_id",
            "root_invoice_type",
            "reference_issue_date",
            "reason",
        ):
            if not _required_value(metadata.get(name)):
                errors.append(f"{name} is required")
        if metadata.get("root_invoice_type") not in {"vat_invoice", "sales_invoice"}:
            errors.append("root_invoice_type must be vat_invoice or sales_invoice")
        if not _valid_iso_date(metadata.get("reference_issue_date")):
            errors.append("reference_issue_date must use YYYY-MM-DD")
        elif _valid_iso_date(issue_date) and metadata["reference_issue_date"] > issue_date:
            errors.append("reference_issue_date cannot be later than issue_date")

        if document_type == "adjustment_invoice":
            direction = metadata.get("adjustment_direction")
            if direction not in {"increase", "decrease"}:
                errors.append("adjustment_direction must be increase or decrease")
            delta = _decimal(metadata.get("adjustment_delta_signed"))
            if delta is None:
                errors.append("adjustment_delta_signed must be a finite valid number")
            elif direction == "increase" and delta <= 0:
                errors.append("increase adjustment must have a positive signed delta")
            elif direction == "decrease" and delta >= 0:
                errors.append("decrease adjustment must have a negative signed delta")
            if "vat_amount" in metadata:
                subtotal = _decimal(metadata.get("subtotal"))
                vat = _decimal(metadata.get("vat_amount"))
                if subtotal is None or vat is None:
                    errors.append("subtotal and vat_amount must be finite valid numbers")
                elif total_amount is not None and subtotal + vat != total_amount:
                    errors.append("subtotal + vat_amount does not match total_amount")
                if items_valid and subtotal is not None and item_total != subtotal:
                    errors.append("line_items total does not match subtotal")
            elif "subtotal" in metadata:
                subtotal = _decimal(metadata.get("subtotal"))
                if subtotal is None:
                    errors.append("subtotal must be a finite valid number")
                elif total_amount is not None and subtotal != total_amount:
                    errors.append("subtotal does not match total_amount")
                if items_valid and subtotal is not None and item_total != subtotal:
                    errors.append("line_items total does not match subtotal")
        else:
            if metadata.get("replacement_mode") != "replace_entire_original":
                errors.append("replacement_mode must replace the entire original")
            if total_amount is not None and "scenario_expected" in metadata:
                expected = metadata.get("scenario_expected") or {}
                replacement_total = _decimal(expected.get("replacement_total"))
                if replacement_total is not None and replacement_total != total_amount:
                    errors.append("replacement total does not match scenario replacement_total")

    if document_type == "state_budget_payment":
        if metadata.get("form_code") != "02":
            errors.append("state_budget_payment form_code must be 02")
        if metadata.get("form_symbol") != "C1-02/NS":
            errors.append("state_budget_payment form_symbol must be C1-02/NS")
        if not _valid_iso_date(metadata.get("payment_date")):
            errors.append("payment_date must use YYYY-MM-DD")
        if not isinstance(metadata.get("payment_lines"), list) or not metadata["payment_lines"]:
            errors.append("payment_lines must be a non-empty list")
        else:
            payment_total = Decimal("0")
            for index, line in enumerate(metadata["payment_lines"]):
                if not isinstance(line, dict):
                    errors.append(f"payment_lines[{index}] must be an object")
                    continue
                for key in ("content", "chapter_code", "sub_item_code", "tax_period"):
                    if not _required_text(line.get(key)):
                        errors.append(f"payment_lines[{index}].{key} is required")
                amount = _decimal(line.get("amount"))
                if amount is None or amount <= 0:
                    errors.append(f"payment_lines[{index}].amount must be positive and finite")
                else:
                    payment_total += amount
            if total_amount is not None and payment_total != total_amount:
                errors.append("payment_lines total does not match total_amount")
        if not _required_text(metadata.get("amount_in_words")):
            errors.append("amount_in_words is required")

    if document_type == "tax_notice":
        if metadata.get("notice_code") != "01/NVT":
            errors.append("tax_notice notice_code must be 01/NVT")
        if not _required_text(metadata.get("content")):
            errors.append("content is required")
        deadline = metadata.get("deadline_date")
        if not _valid_iso_date(deadline):
            errors.append("deadline_date must use YYYY-MM-DD")
        elif _valid_iso_date(issue_date) and deadline < issue_date:
            errors.append("deadline_date cannot be earlier than notice_date")
        obligations = metadata.get("tax_obligations")
        if not isinstance(obligations, list) or not obligations:
            errors.append("tax_obligations must be a non-empty list")
        else:
            obligation_total = Decimal("0")
            for index, obligation in enumerate(obligations):
                if not isinstance(obligation, dict):
                    errors.append(f"tax_obligations[{index}] must be an object")
                    continue
                for key in ("obligation_type", "tax_period"):
                    if not _required_text(obligation.get(key)):
                        errors.append(f"tax_obligations[{index}].{key} is required")
                amount = _decimal(obligation.get("amount"))
                if amount is None or amount < 0:
                    errors.append(f"tax_obligations[{index}].amount must be non-negative and finite")
                else:
                    obligation_total += amount
            if total_amount is not None and obligation_total != total_amount:
                errors.append("tax_obligations total does not match total_due")

    if document_type == "fee_receipt":
        if metadata.get("template_code") not in {"EBL01", "EBL02"}:
            errors.append("fee_receipt template_code must be EBL01 or EBL02")
        if metadata.get("display_form_code") != "01/PLPĐT":
            errors.append("fee_receipt display_form_code must be 01/PLPĐT")
        serial = metadata.get("serial", "")
        if not isinstance(serial, str) or not re.fullmatch(r"\d{2}T[A-Z]{2}", serial):
            errors.append("fee_receipt serial must use YYTAA format")
        elif _valid_iso_date(issue_date) and serial[:2] != issue_date[2:4]:
            errors.append("fee_receipt serial year must match issue_date")
        receipt_number = metadata.get("receipt_number", "")
        if (
            not isinstance(receipt_number, str)
            or not receipt_number.isdigit()
            or not 1 <= len(receipt_number) <= 8
        ):
            errors.append("receipt_number must contain 1 to 8 digits")
        if not _required_text(metadata.get("revenue_type")):
            errors.append("revenue_type is required")
        if not _required_text(metadata.get("amount_in_words")):
            errors.append("amount_in_words is required")

    if document_type == "pit_withholding":
        if metadata.get("template_code") != "03/TNCN":
            errors.append("pit_withholding template_code must be 03/TNCN")
        serial = metadata.get("serial", "")
        if not isinstance(serial, str) or not re.fullmatch(r"CT\d{2}[A-Z]{2}", serial):
            errors.append("PIT withholding serial must use CTYYAA format")
        elif _valid_iso_date(issue_date) and serial[2:4] != issue_date[2:4]:
            errors.append("PIT withholding serial year must match issue_date")
        certificate_number = metadata.get("certificate_number", "")
        if (
            not isinstance(certificate_number, str)
            or not certificate_number.isdigit()
            or not 1 <= len(certificate_number) <= 8
        ):
            errors.append("certificate_number must contain 1 to 8 digits")

        monetary_fields = (
            "taxable_income",
            "compulsory_insurance",
            "charitable_contributions",
            "withheld_tax",
        )
        amounts = {name: _decimal(metadata.get(name)) for name in monetary_fields}
        for name, amount in amounts.items():
            if amount is None:
                errors.append(f"{name} must be a finite valid number")
            elif amount < 0:
                errors.append(f"{name} cannot be negative")
        if all(amount is not None for amount in amounts.values()):
            deductions = amounts["compulsory_insurance"] + amounts["charitable_contributions"]
            if deductions > amounts["taxable_income"]:
                errors.append("deductions cannot exceed taxable_income")
            if amounts["withheld_tax"] > amounts["taxable_income"]:
                errors.append("withheld_tax cannot exceed taxable_income")
            if total_amount is not None and amounts["withheld_tax"] != total_amount:
                errors.append("withheld_tax does not match total_amount")
        if not (
            _required_text(getattr(doc, "recipient_tax_code", None))
            or _required_text(metadata.get("citizen_id"))
        ):
            errors.append("individual_tax_code or citizen_id is required")
        if not _valid_iso_date(metadata.get("payment_date")):
            errors.append("payment_date must use YYYY-MM-DD")

    return errors
