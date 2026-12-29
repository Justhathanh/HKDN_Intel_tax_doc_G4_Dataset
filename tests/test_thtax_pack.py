import csv
import xml.etree.ElementTree as ET

from dataset_generator.thtax_pack import build_pack

COMPANY = {"id": "t", "legal_name": "CÔNG TY THỬ (GIẢ LẬP)", "tax_code": "9911112222", "address": "Số 1"}


def test_pack_matches_expected_and_upload_has_no_answers(tmp_path):
    out = build_pack(COMPANY, tmp_path, count=2, seed=7)
    rows = list(csv.DictReader(open(out / "expected.csv", encoding="utf-8-sig")))
    assert all((out / "files" / r["file"]).exists() for r in rows)
    first = next(r for r in rows if r["case"] == "xml")
    root = ET.parse(out / "files" / first["file"]).getroot()
    assert root.tag == "HDon"
    assert root.findtext("DLHDon/TTChung/SHDon") == first["invoice_number"]
    import zipfile
    names = zipfile.ZipFile(tmp_path / f"{out.name}-upload.zip").namelist()
    assert "expected.csv" not in names and len(names) == len(rows)
