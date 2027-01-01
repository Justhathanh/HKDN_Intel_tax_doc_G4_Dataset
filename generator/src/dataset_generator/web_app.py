
from __future__ import annotations

from dataset_generator.thtax_pack import build_pack

import json
import re
import shutil
import uuid
from pathlib import Path

import streamlit as st

from dataset_generator.batch_generator import create_batch
from dataset_generator.registry import DOCUMENT_TYPE_REGISTRY


ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = ROOT / "configs"
COMPANY_FILE = CONFIG_DIR / "companies.json"
OUTPUT_ROOT = ROOT / "datasets" / "companies"


DEFAULT_COMPANIES = [
    {
        "id": "company-a",
        "name": "Công ty khách hàng doanh nghiệp mẫu A",
        "legal_name": "CÔNG TY TNHH KHÁCH HÀNG DOANH NGHIỆP MẪU A",
        "tax_code": "9911112222",
        "address": "Số 456 Đường Võ Văn Tần, Phường 5, Quận 3, TP. Hồ Chí Minh",
        "industry": "Thương mại",
        "active": True,
    },
    {
        "id": "company-b",
        "name": "Công ty đối tác kế toán Demo B",
        "legal_name": "CÔNG TY CỔ PHẦN ĐỐI TÁC KẾ TOÁN DEMO B",
        "tax_code": "9922223333",
        "address": "Số 79 Đường Điện Biên Phủ, Quận Bình Thạnh, TP. Hồ Chí Minh",
        "industry": "Dịch vụ",
        "active": True,
    },
    {
        "id": "company-c",
        "name": "Doanh nghiệp tư nhân thử nghiệm C",
        "legal_name": "DOANH NGHIỆP TƯ NHÂN THỬ NGHIỆM C",
        "tax_code": "9933334444-002",
        "address": "Số 12 Đường Xa Lộ Hà Nội, TP. Thủ Đức, TP. Hồ Chí Minh",
        "industry": "Sản xuất",
        "active": True,
    },
]


def load_companies() -> list[dict]:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    if not COMPANY_FILE.exists():
        save_companies(DEFAULT_COMPANIES)

    try:
        data = json.loads(COMPANY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else DEFAULT_COMPANIES
    except (OSError, json.JSONDecodeError):
        return DEFAULT_COMPANIES


def save_companies(companies: list[dict]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    COMPANY_FILE.write_text(
        json.dumps(companies, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def slug(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or "company"


def get_batch_manifests() -> list[Path]:
    """Tìm Manifest của cả Batch mới và cấu trúc dữ liệu cũ."""
    if not OUTPUT_ROOT.exists():
        return []

    manifests = set(OUTPUT_ROOT.glob("*/BATCH-*/batch_manifest.json"))
    manifests.update(OUTPUT_ROOT.glob("*/*/*/*/batch_manifest.json"))

    return sorted(
        manifests,
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )


def _safe_company_dir(company_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", company_id):
        raise ValueError("Invalid company ID")
    output_root = OUTPUT_ROOT.resolve()
    company_dir = (OUTPUT_ROOT / company_id).resolve()
    try:
        company_dir.relative_to(output_root)
    except ValueError as exc:
        raise ValueError("Company path is outside the dataset storage directory") from exc
    if company_dir.parent != output_root or company_dir.name != company_id:
        raise ValueError("Invalid company storage path")
    return company_dir


def delete_batch_files(manifest_path: Path) -> None:
    """Delete one generated batch and its adjacent ZIP archives."""
    manifest_path = manifest_path.resolve()
    output_root = OUTPUT_ROOT.resolve()
    batch_dir = manifest_path.parent
    try:
        batch_dir.relative_to(output_root)
    except ValueError as exc:
        raise ValueError("Batch path is outside the dataset storage directory") from exc

    if manifest_path.name != "batch_manifest.json" or not batch_dir.name.startswith("BATCH-"):
        raise ValueError("Invalid batch manifest path")
    if not manifest_path.is_file():
        raise FileNotFoundError("Batch manifest no longer exists")

    shutil.rmtree(batch_dir)
    for suffix in (".zip", "-upload.zip"):
        archive = batch_dir.with_name(batch_dir.name + suffix)
        if archive.is_file():
            archive.unlink()


def delete_selected_batches(manifest_paths: list[Path]) -> int:
    """Delete selected batches, validating all paths before deleting any."""
    resolved = [Path(path).resolve() for path in manifest_paths]
    if len(set(resolved)) != len(resolved):
        raise ValueError("Duplicate batch selection")
    for path in resolved:
        batch_dir = path.parent
        try:
            batch_dir.relative_to(OUTPUT_ROOT.resolve())
        except ValueError as exc:
            raise ValueError("A selected batch is outside the dataset storage directory") from exc
        if path.name != "batch_manifest.json" or not batch_dir.name.startswith("BATCH-") or not path.is_file():
            raise ValueError(f"Invalid or missing batch manifest: {path}")
    for path in resolved:
        delete_batch_files(path)
    return len(resolved)


def delete_company(company_id: str, companies: list[dict]) -> list[dict]:
    """Permanently delete one company profile and all generated local datasets."""
    company_dir = _safe_company_dir(company_id)
    remaining = [company for company in companies if company.get("id") != company_id]
    if len(remaining) == len(companies):
        raise ValueError("Company does not exist in configuration")
    if company_dir.exists():
        if not company_dir.is_dir():
            raise ValueError("Company storage path is not a directory")
        shutil.rmtree(company_dir)
    save_companies(remaining)
    return remaining


def render_generate_tab(active: list[dict]) -> None:
    left, right = st.columns([1.1, 1])

    with left:
        st.subheader("1. Chọn công ty")

        if not active:
            st.info(
                "Chưa có công ty đang hoạt động. "
                "Hãy tạo công ty trong tab Quản lý công ty."
            )
            selected = None
        else:
            labels = {
                f'{company["name"]} · {company["industry"]}': company
                for company in active
            }

            selected_label = st.selectbox(
                "Đơn vị dữ liệu",
                list(labels),
            )
            selected = labels[selected_label]

            st.write(f'**Mã số thuế mẫu:** `{selected["tax_code"]}`')
            st.write(f'**Tên pháp lý:** {selected["legal_name"]}')

    with right:
        st.subheader("2. Chọn loại chứng từ")

        allow_unverified = False

        available_types = [
            key
            for key, spec in DOCUMENT_TYPE_REGISTRY.items()
            if spec.status == "supported"
            or (
                allow_unverified
                and spec.status == "needs_review"
            )
        ]

        selected_types = st.multiselect(
            "Các loại chứng từ trong Batch",
            options=available_types,
            default=(
                ["vat_invoice"]
                if "vat_invoice" in available_types
                else []
            ),
            format_func=lambda key: (
                f"{DOCUMENT_TYPE_REGISTRY[key].display_name}"
                f" · {DOCUMENT_TYPE_REGISTRY[key].status}"
            ),
        )

        counts_by_type: dict[str, int] = {}
        for type_key in selected_types:
            spec = DOCUMENT_TYPE_REGISTRY[type_key]

            with st.expander(spec.display_name):
                st.write(spec.description)
                st.caption(
                    f"Trạng thái: {spec.status} · "
                    f"{'Core/MVP' if spec.in_mvp else 'Extended'} · "
                    f"Hồ sơ pháp lý: {spec.legal_profile_status} · "
                    f"XML schema: {'verified' if spec.xml_schema_verified else 'nội bộ/chưa xác minh'}"
                )
                counts_by_type[type_key] = int(st.number_input(
                    "Số chứng từ hợp lệ",
                    min_value=1,
                    max_value=500,
                    value=10,
                    step=1,
                    key=f"count-{type_key}",
                ))

        adjustment_original_type = "vat_invoice"
        if "adjustment_invoice" in selected_types:
            adjustment_original_type = st.selectbox(
                "Loại hóa đơn gốc cho kịch bản điều chỉnh",
                options=["vat_invoice", "sales_invoice"],
                format_func=lambda value: (
                    "Hóa đơn GTGT" if value == "vat_invoice" else "Hóa đơn bán hàng"
                ),
                help="Hóa đơn gốc và trạng thái sau điều chỉnh sẽ giữ cùng loại. Cả hai lựa chọn đều tạo dữ liệu Core tổng hợp; XML là định dạng nội bộ.",
            )

        direction = st.selectbox(
            "Vai trò công ty mẫu trong hóa đơn",
            ["incoming", "outgoing"],
            format_func=lambda value: (
                "Đầu vào · Công ty là bên mua/nhận"
                if value == "incoming"
                else "Đầu ra · Công ty là bên bán/phát hành"
            ),
        )

        st.caption(
            "Vai trò công ty chỉ được áp dụng cho các loại hóa đơn "
            "phù hợp. Các chứng từ hành chính giữ nguyên vai trò "
            "bên phát hành và bên nhận."
        )

    st.divider()
    st.subheader("3. Cấu hình Batch")

    col1, col2 = st.columns(2)

    with col1:
        seed = st.number_input(
            "Seed",
            min_value=1,
            max_value=2_000_000_000,
            value=42,
            step=1,
        )

    with col2:
        include_negative = st.checkbox(
            "Tạo thêm bộ dữ liệu lỗi",
            value=True,
            disabled="vat_invoice" not in selected_types,
            help=(
                "Negative samples hiện chỉ hỗ trợ VAT Invoice."
            ),
        )

    if "vat_invoice" not in selected_types:
        st.caption(
            "Chưa chọn VAT Invoice: không tạo negative samples."
        )

    st.caption(
        "Bộ dữ liệu lỗi hiện hỗ trợ VAT Invoice. "
        "Không trộn mẫu lỗi vào tập đánh giá dữ liệu hợp lệ."
    )

    if selected_types:
        requested_total = sum(counts_by_type.values())
        scenario_originals = sum(
            counts_by_type[key]
            for key in selected_types
            if key in {"adjustment_invoice", "replacement_invoice"}
        )
        negative_estimate = (
            7 if include_negative and "vat_invoice" in selected_types else 0
        )
        total = requested_total + scenario_originals + negative_estimate
        st.info(
            f"Dự kiến tạo {total} chứng từ/file "
            f"({requested_total} chứng từ theo cấu hình + "
            f"{scenario_originals} hóa đơn gốc liên kết + "
            f"{negative_estimate} mẫu lỗi)."
        )
    else:
        st.info("Hãy chọn ít nhất một loại chứng từ.")

    if st.button(
        "Tạo dataset",
        type="primary",
        disabled=selected is None or not selected_types,
        use_container_width=True,
    ):
        with st.spinner(
            "Đang tạo chứng từ, Ground Truth, Manifest và ZIP..."
        ):
            try:
                archive = create_batch(
                    company=selected,
                    document_types=selected_types,
                    direction=direction,
                    count_per_type=max(counts_by_type.values()),
                    seed=int(seed),
                    include_negative=include_negative,
                    allow_unverified=allow_unverified,
                    adjustment_original_type=adjustment_original_type,
                    counts_by_type=counts_by_type,
                )

                st.success("Đã tạo dataset.")

                try:
                    st.code(str(archive.relative_to(ROOT)))
                except ValueError:
                    st.code(str(archive))

                st.download_button(
                    "Tải Full Dataset (kèm Ground Truth)",
                    data=archive.read_bytes(),
                    file_name=archive.name,
                    mime="application/zip",
                    use_container_width=True,
                )

                upload_archive = archive.with_name(
                    archive.stem + "-upload.zip"
                )
                if upload_archive.exists():
                    st.download_button(
                        "Tải Upload Dataset (chỉ PDF/XML đầu vào)",
                        data=upload_archive.read_bytes(),
                        file_name=upload_archive.name,
                        mime="application/zip",
                        use_container_width=True,
                        help="Không chứa Ground Truth, canonical data hoặc file scan/negative.",
                    )

            except Exception as exc:
                st.error(f"Không thể tạo dataset: {exc}")


def render_companies_tab(companies: list[dict]) -> None:
    st.subheader("Danh sách công ty")

    st.caption(
        "Các công ty ban đầu là hồ sơ giả lập để thử giao diện. "
        "Không sử dụng dữ liệu này như thông tin doanh nghiệp thật."
    )

    for company in companies:
        with st.expander(
            f'{company["name"]} · {company["tax_code"]}'
        ):
            st.write(f'**Tên pháp lý:** {company["legal_name"]}')
            st.write(f'**Ngành:** {company.get("industry", "")}')

            st.write(
                "**Trạng thái:** "
                + (
                    "Đang hoạt động"
                    if company.get("active", True)
                    else "Đã lưu trữ"
                )
            )

            if st.button(
                "Lưu trữ / kích hoạt",
                key=f'toggle-{company["id"]}',
            ):
                company["active"] = not company.get("active", True)
                save_companies(companies)
                st.rerun()

            company_manifests = [
                path for path in get_batch_manifests()
                if path.parent.parent.name == company["id"]
            ]
            st.caption(f"Số batch đang lưu: {len(company_manifests)}")
            confirm_company_delete = st.checkbox(
                "Tôi hiểu thao tác này sẽ xóa vĩnh viễn hồ sơ công ty và toàn bộ dataset/ZIP của công ty",
                key=f'confirm-delete-company-{company["id"]}',
            )
            if st.button(
                "Xóa công ty và dữ liệu",
                key=f'delete-company-{company["id"]}',
                type="secondary",
                disabled=not confirm_company_delete,
            ):
                try:
                    companies = delete_company(company["id"], companies)
                    st.success(f'Đã xóa {company["name"]} và dữ liệu liên quan.')
                    st.rerun()
                except (OSError, ValueError) as exc:
                    st.error(f"Không thể xóa công ty: {exc}")

    st.divider()
    st.subheader("Thêm công ty")

    with st.form("new-company", clear_on_submit=True):
        name = st.text_input("Tên hiển thị *")
        legal_name = st.text_input("Tên pháp lý *")
        tax_code = st.text_input("Mã số thuế *")
        address = st.text_area("Địa chỉ")

        industry = st.selectbox(
            "Ngành nghề",
            [
                "Thương mại",
                "Dịch vụ",
                "Sản xuất",
                "Vận tải",
                "Công nghệ",
                "Khác",
            ],
        )

        submitted = st.form_submit_button("Thêm công ty")

        if submitted:
            if (
                not name.strip()
                or not legal_name.strip()
                or not tax_code.strip()
            ):
                st.error(
                    "Tên hiển thị, tên pháp lý và mã số thuế là bắt buộc."
                )

            elif any(
                company["tax_code"] == tax_code.strip()
                for company in companies
            ):
                st.error(
                    "Mã số thuế đã tồn tại trong danh sách."
                )

            else:
                companies.append(
                    {
                        "id": f"{slug(name)}-{uuid.uuid4().hex[:6]}",
                        "name": name.strip(),
                        "legal_name": legal_name.strip(),
                        "tax_code": tax_code.strip(),
                        "address": address.strip(),
                        "industry": industry,
                        "active": True,
                    }
                )

                save_companies(companies)
                st.success("Đã thêm công ty.")
                st.rerun()


def render_output_tab() -> None:
    st.subheader("Kho dữ liệu đã tạo")

    manifests = get_batch_manifests()
    if not manifests:
        st.info("Chưa có dataset nào.")
        return

    st.caption("Chọn một hoặc nhiều batch bằng checkbox, sau đó xóa hàng loạt. Thao tác chỉ xóa dữ liệu sinh trên máy và các ZIP tương ứng.")
    selected_manifests: list[Path] = []
    for index, manifest in enumerate(manifests):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            company = data.get("company", {})
            company_name = company.get("name", "Unknown")
            batch_id = data.get("batch_id", manifest.parent.name)
            document_types = data.get("document_types", [data.get("document_type", "Unknown")])
            type_label = ", ".join(document_types)

            col_select, col_details = st.columns([0.08, 0.92])
            with col_select:
                if st.checkbox("Chọn", key=f"select-batch-{batch_id}", label_visibility="collapsed"):
                    selected_manifests.append(manifest)
            with col_details:
                with st.expander(f"{company_name} · {type_label} · {batch_id}"):
                    st.write(f'Ngày tạo: {data.get("created_at", "Unknown")}')
                    st.write(f'Số hợp lệ: {data.get("valid_count", 0)} · Số negative: {data.get("negative_count", 0)}')

                    valid_by_type = data.get("valid_count_by_type")
                    if valid_by_type:
                        st.write("Số lượng theo loại:")
                        st.json(valid_by_type)
                    status_by_type = data.get("document_type_status")
                    if status_by_type:
                        st.write("Trạng thái Registry:")
                        st.json(status_by_type)

                    archive = manifest.parent.with_suffix(".zip")
                    if archive.exists():
                        st.download_button(
                            "Tải Full Dataset", data=archive.read_bytes(),
                            file_name=archive.name, mime="application/zip",
                            key=f"dl-full-{batch_id}",
                        )
                    upload_archive = archive.with_name(archive.stem + "-upload.zip")
                    if upload_archive.exists():
                        st.download_button(
                            "Tải Upload Dataset", data=upload_archive.read_bytes(),
                            file_name=upload_archive.name, mime="application/zip",
                            key=f"dl-upload-{batch_id}",
                            help="Chỉ chứa PDF/XML đầu vào; không kèm Ground Truth.",
                        )

                    validation_report = manifest.parent / "validation_report.json"
                    if validation_report.exists():
                        with st.expander("Xem Validation Report"):
                            report_data = json.loads(validation_report.read_text(encoding="utf-8"))
                            st.json(report_data)
        except (OSError, json.JSONDecodeError, KeyError) as exc:
            st.warning(f"Không đọc được Manifest {manifest}: {exc}")

    st.divider()
    st.write(f"Đã chọn **{len(selected_manifests)}** / {len(manifests)} batch")
    confirm_delete = st.checkbox(
        "Tôi xác nhận xóa vĩnh viễn các batch đã chọn cùng ZIP tương ứng",
        key="confirm-delete-selected-batches",
        disabled=not selected_manifests,
    )
    if st.button(
        f"Xóa {len(selected_manifests)} batch đã chọn",
        type="secondary",
        use_container_width=True,
        disabled=not selected_manifests or not confirm_delete,
        key="delete-selected-batches",
    ):
        try:
            deleted_count = delete_selected_batches(selected_manifests)
            st.success(f"Đã xóa {deleted_count} batch và các file ZIP tương ứng.")
            st.rerun()
        except (OSError, ValueError) as exc:
            st.error(f"Không thể xóa batch: {exc}")



def render_thtax_tab(active: list[dict]) -> None:
    st.subheader("Bộ kiểm thử cho repo THTax")
    st.caption(
        "Sinh bộ dữ liệu giả lập để kiểm thử ingestion, phân loại, "
        "trích xuất và xử lý lỗi trên repo THTax."
    )

    if not active:
        st.info("Hãy tạo hoặc kích hoạt công ty trong tab Quản lý công ty.")
        return

    labels = {
        f'{company["name"]} · {company["tax_code"]}': company
        for company in active
    }
    selected_label = st.selectbox(
        "Pháp nhân", list(labels), key="thtax_pack_company"
    )
    company = labels[selected_label]

    st.subheader("1. Chọn loại chứng từ")
    available_types = [
        key for key, spec in DOCUMENT_TYPE_REGISTRY.items()
        if spec.status == "supported"
    ]
    selected_types = st.multiselect(
        "Loại chứng từ cần tạo",
        options=available_types,
        default=["vat_invoice"] if "vat_invoice" in available_types else [],
        format_func=lambda key: DOCUMENT_TYPE_REGISTRY[key].display_name,
        key="thtax_pack_types",
        help="Chọn rõ các loại chứng từ Core muốn bổ sung vào bộ kiểm thử.",
    )
    count = st.number_input(
        "Số chứng từ mỗi loại / mỗi chiều", min_value=1, max_value=200,
        value=2, step=1, key="thtax_pack_count"
    )
    seed = st.number_input(
        "Seed", min_value=1, max_value=1_000_000,
        value=42, step=1, key="thtax_pack_seed"
    )

    selected_extended = [key for key in selected_types if key != "vat_invoice"]
    primary_count = len(selected_types) * int(count) * 2
    linked_count = sum(key in {"adjustment_invoice", "replacement_invoice"} for key in selected_types) * int(count) * 2
    positive_count = len(selected_extended) * int(count) * 2 * 3 + linked_count * 4
    if "vat_invoice" in selected_types:
        positive_count += int(count) * 2 * 6
    unsupported_xml_count = len(selected_extended) * int(count) * 2
    st.caption(
        f"Đã chọn {len(selected_types)} loại · {primary_count} chứng từ chính, {linked_count} hóa đơn gốc liên kết. "
        f"Dự kiến {positive_count} file Core và {unsupported_xml_count} XML không hỗ trợ, chưa tính ca lỗi/trùng/MIXED/boundary. "
        f"MST trên THTax phải trùng: {company['tax_code']}"
    )
    st.warning(
        "THTAX chỉ hỗ trợ XML HDon theo contract tct-hdon-v1. PDF, PNG, JPG của các loại Core mở rộng là ca trích xuất; "
        "XML nội bộ SyntheticTaxDocument được đưa vào Invalid trong ZIP upload để kiểm thử từ chối, không phải XML thuế đã xác minh XSD."
    )
    st.warning(
        "Dữ liệu là giả lập. Tạo lại cùng công ty, seed và số mẫu "
        "sẽ ghi đè bộ dữ liệu tương ứng."
    )

    if st.button(
        "Tạo bộ kiểm thử THTax",
        type="primary",
        use_container_width=True,
        key="generate_thtax_pack",
        disabled=not selected_types,
    ):
        try:
            with st.spinner("Đang tạo bộ kiểm thử THTax..."):
                out = build_pack(
                    company,
                    OUTPUT_ROOT / company["id"] / "thtax-packs",
                    int(count),
                    int(seed),
                    selected_types=selected_types,
                )

            st.session_state["thtax_pack_path"] = str(out)
            st.session_state["thtax_pack_company_id"] = company["id"]
            st.session_state["thtax_pack_config"] = {
                "selected_types": sorted(selected_types),
                "count": int(count),
                "seed": int(seed),
            }
            st.success("Đã tạo bộ kiểm thử thành công.")
        except Exception as exc:
            st.error(f"Không thể tạo bộ dữ liệu: {exc}")

    current_pack_config = {
        "selected_types": sorted(selected_types),
        "count": int(count),
        "seed": int(seed),
    }
    if (
        st.session_state.get("thtax_pack_company_id") == company["id"]
        and st.session_state.get("thtax_pack_config") == current_pack_config
        and st.session_state.get("thtax_pack_path")
    ):
        out = Path(st.session_state["thtax_pack_path"])

        if out.exists():
            st.write(f"Thư mục output: `{out}`")

            upload_archive = out.parent / f"{out.name}-upload.zip"
            full_archive = out.with_suffix(".zip")

            col_upload, col_full = st.columns(2)

            with col_upload:
                if upload_archive.exists():
                    st.download_button(
                        "Tải ZIP để upload",
                        data=upload_archive.read_bytes(),
                        file_name=upload_archive.name,
                        mime="application/zip",
                        key=f"thtax-upload-{company['id']}",
                        help="Không chứa expected.csv hoặc đáp án kiểm thử.",
                    )

            with col_full:
                if full_archive.exists():
                    st.download_button(
                        "Tải ZIP đầy đủ",
                        data=full_archive.read_bytes(),
                        file_name=full_archive.name,
                        mime="application/zip",
                        key=f"thtax-full-{company['id']}",
                        help="Giải nén thành dataset/ với documents, mixed, duplicate, ground_truth, manifest, index và validation report.",
                    )
        else:
            st.warning("Thư mục bộ kiểm thử không còn tồn tại.")
def main() -> None:
    st.set_page_config(
        page_title="THTAX Dataset Studio",
        page_icon="🧾",
        layout="wide",
    )

    st.title("Synthetic Invoice & Document Dataset Studio")

    st.caption(
        "Tạo, kiểm định và quản lý bộ dữ liệu hóa đơn/chứng từ giả lập "
        "cho nhiều dự án và quy trình kiểm thử."
    )

    st.warning(
        "Dữ liệu tạo bởi ứng dụng là dữ liệu giả lập, "
        "không phải chứng từ thật và không có giá trị pháp lý."
    )

    companies = load_companies()
    active = [
        company
        for company in companies
        if company.get("active", True)
    ]

    tab_pack, tab_generate, tab_companies, tab_output = st.tabs(
        [
            "THTAX Acceptance",
            "General Dataset",
            "Quản lý công ty",
            "Kho dữ liệu",
        ]
    )

    with tab_pack:
        render_thtax_tab(active)

    with tab_generate:
        render_generate_tab(active)

    with tab_companies:
        render_companies_tab(companies)

    with tab_output:
        render_output_tab()


if __name__ == "__main__":
    main()

