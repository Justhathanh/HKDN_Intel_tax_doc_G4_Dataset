"""Default company profiles stay aligned with canonical invoice buyer data."""
import json
from pathlib import Path

from dataset_generator.factory import BUYERS
from dataset_generator.web_app import DEFAULT_COMPANIES


def test_default_company_profiles_match_canonical_buyers():
    expected = {(name, address, tax_id) for name, address, tax_id in BUYERS}
    actual = {(company["legal_name"], company["address"], company["tax_code"])
              for company in DEFAULT_COMPANIES}
    assert actual == expected


def test_versioned_company_config_matches_web_defaults():
    config_path = Path(__file__).parents[1] / "configs" / "companies.json"
    configured = json.loads(config_path.read_text(encoding="utf-8"))
    fields = ("id", "name", "legal_name", "tax_code", "address", "industry", "active")
    assert [{key: row[key] for key in fields} for row in configured] == [
        {key: row[key] for key in fields} for row in DEFAULT_COMPANIES
    ]
