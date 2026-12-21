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

def test_load_companies_migrates_legacy_defaults_and_preserves_custom_profiles(tmp_path, monkeypatch):
    import dataset_generator.web_app as web_app

    monkeypatch.setattr(web_app, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(web_app, "COMPANY_FILE", tmp_path / "companies.json")
    legacy = [
        {"id": "company-a", "name": "Công ty mẫu A",
         "legal_name": "CÔNG TY TNHH THƯƠNG MẠI MẪU A", "tax_code": "9901111222",
         "address": "Địa chỉ giả lập", "industry": "Thương mại", "active": False},
        {"id": "company-custom", "name": "Custom", "legal_name": "CUSTOM CO",
         "tax_code": "1234567890", "address": "Custom address", "industry": "Other", "active": True},
    ]
    web_app.COMPANY_FILE.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")

    loaded = web_app.load_companies()

    assert loaded[0]["tax_code"] == "9911112222"
    assert loaded[0]["legal_name"] == "CÔNG TY TNHH KHÁCH HÀNG DOANH NGHIỆP MẪU A"
    assert loaded[0]["active"] is False
    assert loaded[1] == legacy[1]
