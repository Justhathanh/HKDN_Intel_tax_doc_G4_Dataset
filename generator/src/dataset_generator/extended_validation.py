"""Structural validation for extended synthetic documents.

These checks validate internal data consistency only. They do not establish
legal or tax-schema compliance.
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
    """Return a finite Decimal, or None for invalid/non-finite input."""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _required_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_extended_document(doc: Any) -> list[str]:
    """Check structural and arithmetic integrity, not legal compliance."""
    errors: list[str] = []

    if not _required_text(getattr(doc, "document_id", None)):
        errors.append("document_id is required")

    document_type = getattr(doc, "document_type", None)
    if document_type not in EXTENDED_GENERATOR_TYPES:
        errors.append(f"unsupported extended document type: {document_type}")

    for field_name in ("title", "reference_code", "issuer_name", "recipient_name"):
        if not _required_text(getattr(doc, field_name, None)):
            errors.append(f"{field_name} is required")

    metadata = getattr(doc, "metadata", None)
    if metadata is None:
        metadata = {}
    elif not isinstance(metadata, dict):
        errors.append("metadata must be an object")
        metadata = {}

    if document_type in EXTENDED_GENERATOR_TYPES:
        spec = get_document_type(document_type)
        for schema_field in spec.required_fields:
            paths = spec.model_paths_for(schema_field)
            if not paths:
                errors.append(f"{schema_field} has no generator mapping")
                continue
            for path in paths:
                value: Any = doc
                for part in path.split("."):
                    value = (
                        value.get(part)
                        if isinstance(value, dict)
                        else getattr(value, part, None)
                    )
                    if value is None:
                        break
                if value is None or value == "":
                    errors.append(
                        f"required schema field '{schema_field}' is missing ({path})"
                    )

    issue_date = getattr(doc, "issue_date", None)
    try:
        if not isinstance(issue_date, str):
            raise ValueError
        date.fromisoformat(issue_date)
        if len(issue_date) != 10:
            raise ValueError
    except (TypeError, ValueError):
        errors.append("issue_date must use YYYY-MM-DD")

    total_amount = _decimal(getattr(doc, "total_amount", None))
    if total_amount is None:
        errors.append("total_amount must be a finite valid number")
    elif total_amount < 0:
        errors.append("total_amount cannot be negative")

    items = getattr(doc, "items", None)
    if not isinstance(items, list) or not items:
        errors.append("at least one line item is required")
    else:
        item_total = Decimal("0")
        all_amounts_present = True

        for index, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(f"items[{index}] must be an object")
                all_amounts_present = False
                continue

            for field_name in ("name", "unit"):
                if not _required_text(item.get(field_name)):
                    errors.append(f"items[{index}].{field_name} is required")

            values: dict[str, Decimal] = {}
            for field_name in ("quantity", "unit_price", "amount"):
                if field_name not in item:
                    errors.append(f"items[{index}].{field_name} is required")
                    if field_name == "amount":
                        all_amounts_present = False
                    continue

                number = _decimal(item[field_name])
                if number is None:
                    errors.append(
                        f"items[{index}].{field_name} must be a finite valid number"
                    )
                    if field_name == "amount":
                        all_amounts_present = False
                    continue
                values[field_name] = number

            quantity = values.get("quantity")
            if quantity is not None and quantity <= 0:
                errors.append(f"items[{index}].quantity must be positive")

            unit_price = values.get("unit_price")
            if unit_price is not None and unit_price < 0:
                errors.append(f"items[{index}].unit_price cannot be negative")

            amount = values.get("amount")
            if amount is not None:
                if amount < 0:
                    errors.append(f"items[{index}].amount cannot be negative")
                item_total += amount
            else:
                all_amounts_present = False

        if all_amounts_present and total_amount is not None:
            if "vat_amount" in metadata:
                subtotal = _decimal(metadata.get("subtotal"))
                vat_amount = _decimal(metadata.get("vat_amount"))
                if subtotal is None or vat_amount is None:
                    errors.append(
                        "subtotal and vat_amount must be finite valid numbers"
                    )
                else:
                    if subtotal < 0 or vat_amount < 0:
                        errors.append("subtotal and vat_amount cannot be negative")
                    if item_total != subtotal:
                        errors.append("line_items total does not match subtotal")
                    if subtotal + vat_amount != total_amount:
                        errors.append(
                            "subtotal + vat_amount does not match total_amount"
                        )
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

    # Document-specific identifiers and business constraints.
    if document_type == "sales_invoice":
        if metadata.get("form_number") != "02/BH":
            errors.append("sales_invoice template_code must be 02/BH")

    if document_type in {"adjustment_invoice", "replacement_invoice"}:
        if not _required_text(metadata.get("reference_series")):
            errors.append("reference_series is required")
        if not _required_text(metadata.get("reference_invoice_number")):
            errors.append("reference_invoice_number is required")
        if not _required_text(metadata.get("reason")):
            errors.append("reason is required")

    if document_type == "fee_receipt":
        if metadata.get("template_code") not in {"EBL01", "EBL02"}:
            errors.append("fee_receipt template_code must be EBL01 or EBL02")
        serial = metadata.get("serial", "")
        if not isinstance(serial, str) or not re.fullmatch(r"\d{2}T[A-Z]{2}", serial):
            errors.append("fee_receipt serial must use YYTAA format")
        elif isinstance(issue_date, str) and serial[:2] != issue_date[2:4]:
            errors.append("fee_receipt serial year must match issue_date")
        receipt_number = metadata.get("receipt_number", "")
        if (
            not isinstance(receipt_number, str)
            or not receipt_number.isdigit()
            or not 1 <= len(receipt_number) <= 8
        ):
            errors.append("receipt_number must contain 1 to 8 digits")

    if document_type == "pit_withholding":
        if metadata.get("template_code") != "03/TNCN":
            errors.append("pit_withholding template_code must be 03/TNCN")
        serial = metadata.get("serial", "")
        if not isinstance(serial, str) or not re.fullmatch(r"CT\d{2}[A-Z]{2}", serial):
            errors.append("PIT withholding serial must use CTYYAA format")
        elif isinstance(issue_date, str) and serial[2:4] != issue_date[2:4]:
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
        amounts = {
            name: _decimal(metadata.get(name))
            for name in monetary_fields
        }
        for name, amount in amounts.items():
            if amount is None:
                errors.append(f"{name} must be a finite valid number")
            elif amount < 0:
                errors.append(f"{name} cannot be negative")
        if all(amount is not None for amount in amounts.values()):
            if (
                amounts["compulsory_insurance"]
                + amounts["charitable_contributions"]
                > amounts["taxable_income"]
            ):
                errors.append("deductions cannot exceed taxable_income")
            if amounts["withheld_tax"] > amounts["taxable_income"]:
                errors.append("withheld_tax cannot exceed taxable_income")

    if document_type == "state_budget_payment":
        payment_date = metadata.get("payment_date")
        try:
            if not isinstance(payment_date, str):
                raise ValueError
            date.fromisoformat(payment_date)
        except (TypeError, ValueError):
            errors.append("payment_date must use YYYY-MM-DD")

    return errors
