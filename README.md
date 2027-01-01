# THTAX Synthetic Tax Invoice Dataset Generator

Repository tạo **bộ dữ liệu hóa đơn và chứng từ thuế giả lập** phục vụ phát triển, kiểm thử và nghiệm thu hệ thống THTAX. Generator hiện có 8 profile Supported – Core: hóa đơn GTGT, hóa đơn bán hàng, hóa đơn điều chỉnh, hóa đơn thay thế, giấy nộp tiền NSNN, thông báo nghĩa vụ thuế 01/NVT, biên lai thu phí/lệ phí và chứng từ khấu trừ TNCN. Mỗi profile có canonical fields, validation, PDF/XML nội bộ, Ground Truth và manifest riêng.

> **Chỉ dùng cho kiểm thử.** Tất cả dữ liệu trong repository là dữ liệu giả lập, không đại diện cho doanh nghiệp hay giao dịch thật và không có giá trị pháp lý. Bản thể hiện phải hiển thị watermark “DỮ LIỆU GIẢ LẬP - KHÔNG CÓ GIÁ TRỊ PHÁP LÝ”. Repository không phát hành hóa đơn, không tạo chữ ký số hợp lệ và không tạo mã xác thực/mã của cơ quan thuế.

## 1. Mục tiêu và phạm vi

Repository chịu trách nhiệm:

- Sinh 8 profile Supported – Core hiện có: VAT invoice, sales invoice, adjustment invoice, replacement invoice, state-budget payment, tax notice 01/NVT, fee receipt và PIT withholding certificate.
- Giữ dữ liệu nhất quán giữa bản thể hiện PDF, dữ liệu canonical, Ground Truth và manifest.
- Sinh các tình huống hợp lệ, sai dữ liệu nghiệp vụ và file lỗi để kiểm thử ingestion.
- Xuất dữ liệu theo từng chứng từ hoặc theo batch; hỗ trợ Full Dataset và Upload Dataset.
- Cung cấp CLI và giao diện Web local để cấu hình, tạo và tải dataset.

**Không thuộc phạm vi:** xử lý nghiệp vụ của THTAX Core, tiếp nhận dữ liệu khách hàng thật, phát hành hóa đơn điện tử, ký số, kết nối cơ quan thuế hoặc triển khai engine nhận dạng/trích xuất tài liệu.

## 2. Format hóa đơn GTGT — chuẩn dữ liệu trọng tâm

### 2.1. Căn cứ xây dựng

Format hóa đơn được xây dựng theo các quy định về nội dung hóa đơn điện tử, lấy các văn bản sau làm baseline tại thời điểm cập nhật README:

- **Nghị định 254/2026/NĐ-CP**, đặc biệt quy định về nội dung hóa đơn tại Điều 10 và phụ lục nội dung hóa đơn; hiệu lực từ 01/07/2026.
- **Thông tư 91/2026/TT-BTC**, hướng dẫn một số nội dung của Luật Quản lý thuế và Nghị định 254/2026/NĐ-CP; hiệu lực từ 01/07/2026.
- **Quyết định 1233/QĐ-CT** và tài liệu kỹ thuật liên quan được ghi nhận trong hồ sơ baseline của repository.

Nguồn và trạng thái rà soát được quản lý tại [docs/LEGAL_AND_SCHEMA_BASELINE.md](docs/LEGAL_AND_SCHEMA_BASELINE.md). Khi thay đổi quy tắc, cần cập nhật văn bản áp dụng, điều/khoản hoặc phụ lục, phiên bản và ngày hiệu lực trước khi thay đổi generator.

### 2.2. Bố cục bản thể hiện

Hóa đơn GTGT mẫu được tổ chức theo các vùng thông tin chính:

1. **Phần nhận diện hóa đơn:** tên hóa đơn, ký hiệu mẫu số, ký hiệu hóa đơn và số hóa đơn.
2. **Thông tin người bán:** tên đơn vị, địa chỉ và mã số thuế.
3. **Thông tin người mua:** tên đơn vị/cá nhân, địa chỉ và thông tin định danh phù hợp với trường hợp áp dụng.
4. **Thông tin lập hóa đơn:** ngày lập, thời điểm ký số và các thông tin liên quan.
5. **Bảng hàng hóa, dịch vụ:** tên hàng hóa/dịch vụ, đơn vị tính, số lượng, đơn giá và thành tiền chưa có thuế.
6. **Khu vực thuế và thanh toán:** thuế suất, tiền thuế theo từng mức thuế suất, tổng tiền thuế GTGT và tổng tiền thanh toán đã có thuế.
7. **Thông tin bổ sung:** chiết khấu thương mại, phí/lệ phí, khuyến mại, ghi chú và các nội dung liên quan nếu phát sinh.
8. **Khu vực chữ ký/mã:** thông tin chữ ký người bán/người mua và mã cơ quan thuế trong trường hợp tương ứng.

Các trường có điều kiện phải được mô hình hóa theo đúng trường hợp áp dụng; không mặc định mọi hóa đơn đều phải có chữ ký số người mua hoặc mã cơ quan thuế.

### 2.3. Các profile chứng từ Supported – Core

| Profile | Phạm vi generator | Contract chính |
|---|---|---|
| `vat_invoice` | Hóa đơn GTGT | Bên bán/mua, dòng hàng, thuế suất, tổng tiền và định danh hóa đơn. |
| `sales_invoice` | Hóa đơn bán hàng 02/BH cho phương pháp tính thuế trực tiếp | Định danh hóa đơn, người bán, người mua khi có, hàng hóa/dịch vụ, phương pháp tính thuế và tổng tiền. |
| `adjustment_invoice` | Hóa đơn điều chỉnh VAT hoặc bán hàng | ID hóa đơn gốc, số/ký hiệu/ngày gốc, lý do, chiều tăng/giảm, delta có dấu và trạng thái sau điều chỉnh. |
| `replacement_invoice` | Hóa đơn thay thế | ID hóa đơn gốc, số/ký hiệu/ngày gốc, lý do và tổng tiền thay thế độc lập. |
| `state_budget_payment` | Giấy nộp tiền NSNN mẫu 02 / C1-02/NS | Người nộp, người nộp thay, Kho bạc, cơ quan thu, phương thức, chương/tiểu mục, kỳ thuế và khoản nộp. |
| `tax_notice` | Thông báo nghĩa vụ thuế 01/NVT | Cơ quan thuế, người nộp thuế, số thông báo, nghĩa vụ thuế, tổng phải nộp và hạn nộp. |
| `fee_receipt` | Biên lai điện tử EBL02 | Đơn vị thu, người nộp, loại phí/lệ phí, số biên lai, số tiền và số tiền bằng chữ. |
| `pit_withholding` | Chứng từ khấu trừ TNCN 03/TNCN | Đơn vị khấu trừ, cá nhân nhận, kỳ/loại thu nhập, thu nhập chịu thuế, khoản giảm trừ và thuế đã khấu trừ. |

`non_tax_document` vẫn là `planned`, không thuộc 8 profile Core hiện có.

Supported – Core chỉ xác nhận khả năng sinh dữ liệu tổng hợp và vượt qua contract nội bộ. XML hiện dùng `thtax-synthetic-internal-v1`, chưa phải XSD thuế chính thức; không tạo chữ ký số thật, mã xác thực cơ quan thuế hoặc xác nhận thanh toán/Kho bạc.

### THTAX Acceptance v2: phân biệt chứng từ và định dạng được hỗ trợ

- HDon VAT (`tct-hdon-v1`): XML tương thích parser hiện tại; không đồng nghĩa XML pháp lý đã xác minh XSD/chữ ký.
- Bảy profile mở rộng: PDF/JPG/PNG là ca trích xuất; XML nội bộ `SyntheticTaxDocument` phải mang kỳ vọng `xml_unsupported_variant`, nằm trong `inputs/Invalid/` của ZIP upload. Full ZIP giữ XML cùng canonical để đối chiếu, không tính vào độ chính xác OCR.
- Mỗi hóa đơn điều chỉnh/thay thế có hóa đơn gốc thật trong cùng pack và `relationship.json` trỏ tới file gốc. MST người nộp và pháp nhân phải nhất quán.
- `dataset_index.csv` và `expected.csv` trong Full ZIP đối chiếu từ `sample_id` tới `input_path`, SHA-256, profile đầu vào, kỳ vọng pipeline, lỗi và quy tắc review. `ground_truth/fields.json` chỉ gắn cờ score cho input hợp lệ; canonical JSON là bằng chứng, không phải tập các trường mặc định cần OCR.
- ZIP upload chỉ có input và manifest trung tính. Không đưa đáp án / ground truth vào THTAX. Ca ảnh/scan vẫn phải qua review nếu OCR có độ tin cậy thấp.

### 2.4. Nguyên tắc dữ liệu


- PDF, XML nội bộ, canonical data, Ground Truth và manifest của cùng một chứng từ phải liên kết với cùng một nguồn dữ liệu chuẩn.
- Dữ liệu người bán/người mua, dòng hàng, số lượng, đơn giá, thuế suất và tổng tiền phải nhất quán về mặt tính toán.
- Phân biệt **giá trị hiển thị** trên chứng từ với **giá trị chuẩn hóa** dùng để kiểm thử.
- Mẫu hợp lệ và mẫu lỗi phải có trạng thái/nhãn rõ ràng; không trộn mẫu lỗi vào tập dữ liệu hợp lệ.
- Dữ liệu định danh, mã số thuế và thông tin doanh nghiệp đều là dữ liệu giả lập.

### 2.5. Giới hạn pháp lý và schema

PDF là **bản thể hiện giả lập phục vụ kiểm thử**, không phải hóa đơn điện tử được phát hành hợp pháp. XML hiện tại là định dạng nội bộ phục vụ kiểm thử tích hợp; chưa được xác nhận là schema XML hóa đơn điện tử chính thức. Không được mô tả XML là hợp lệ theo chuẩn cơ quan thuế nếu chưa có schema chính thức, phiên bản, nguồn và kiểm thử tương ứng.

## 3. Kiến trúc dữ liệu

`Input/config → Document Type → Canonical Model → Validation → PDF/XML/Image Export → Ground Truth + Manifest`

Mỗi chứng từ được sinh từ một dữ liệu chuẩn (canonical model). Các đầu ra phải phản ánh cùng dữ liệu và được liên kết bằng `document_id`, đường dẫn artifact và mã băm trong manifest.

## 4. Cấu trúc repository

| Đường dẫn | Chức năng |
|---|---|
| `generator/src/dataset_generator/` | Mã nguồn generator, validation, CLI và Web UI |
| `templates/` | Template bản thể hiện chứng từ |
| `schemas/legal/` | Schema/tài liệu pháp lý đã được đưa vào repository |
| `schemas/thtax_core/` | Mapping và contract tích hợp THTAX Core |
| `configs/` | Cấu hình công ty mẫu và cấu hình generator |
| `docs/` | Baseline pháp lý, từ điển trường và contract xuất dữ liệu |
| `datasets/` | Nơi lưu dataset được sinh; không commit các batch lớn |

## 5. Cài đặt repository

### Yêu cầu

- Git
- Python **3.11 trở lên**
- Windows, macOS hoặc Linux

### Bước 1 — Clone repository

```bash
git clone https://github.com/Justhathanh/HKDN_Intel_tax_doc_G4_Dataset.git
cd HKDN_Intel_tax_doc_G4_Dataset
```

### Bước 2 — Tạo môi trường ảo

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Bước 3 — Cài đặt

Cài generator và các dependency runtime:

```bash
python -m pip install --upgrade pip
python -m pip install -e .
```

Nếu cần chạy bộ kiểm thử phát triển:

```bash
python -m pip install -e ".[dev]"
python -m pytest -v
```

## 6. Tạo dataset bằng CLI

### Chạy chế độ tương tác

```bash
python -m dataset_generator.cli
```

CLI lần lượt hỏi:

1. Loại chứng từ (`vat_invoice` hoặc `all` để tạo tất cả profile Supported – Core).
2. Số lượng chứng từ hợp lệ cho mỗi loại.
3. Có tạo thêm mẫu lỗi nghiệp vụ và file lỗi không.
4. Có đóng gói kết quả thành ZIP không.
5. Tên thư mục và file ZIP.

Nhấn Enter để sử dụng giá trị mặc định được hiển thị ở từng câu hỏi.

### Tạo THTAX Acceptance pack bằng CLI

CLI có chế độ chuyên biệt dùng đúng builder với tab **THTAX Acceptance** trên Streamlit:

```bash
python -m dataset_generator.cli --thtax-acceptance --count 5 --seed 42 --output datasets/companies --company-id company-a --company-name "CÔNG TY GIẢ LẬP A" --company-tax-code 9911112222 --company-address "Địa chỉ giả lập"
```

Chế độ này tạo đồng thời thư mục pack, Upload ZIP và Full Dataset ZIP. Cấu trúc bên trong Full Dataset ZIP được chuẩn hóa theo document-centric:

```text
dataset/
├── documents/
│   └── tax_invoice467/
│       ├── tax_invoice467.pdf
│       ├── tax_invoice467-layout-b.pdf
│       ├── tax_invoice467_scan.pdf
│       ├── tax_invoice467.jpg
│       ├── tax_invoice467.png
│       └── tax_invoice467.xml
├── mixed/
├── duplicate/
├── ground_truth/
│   ├── documents.json
│   ├── fields.json
│   ├── classification.json
│   ├── relationships.json
│   └── pages.json
├── manifest.json
├── dataset_index.csv
└── validation_report.json
```

Trong tab **THTAX Acceptance**, người dùng chọn trực tiếp các loại chứng từ có trạng thái `supported` (giống cơ chế multiselect ở tab General) và số chứng từ cho mỗi loại/mỗi chiều incoming-outgoing. Không chọn ngẫu nhiên loại chứng từ. Chỉ các loại được chọn mới được sinh; nếu chọn VAT Invoice, pack bổ sung các biến thể scan/layout và ca acceptance chuyên biệt. Mỗi chứng từ Core mở rộng có đủ `PDF + PNG + XML` trong cùng thư mục. XML của các profile mở rộng là XML nội bộ tổng hợp, không phải schema chính thức và không mặc nhiên được THTAX parser hiện tại hỗ trợ.

Mỗi chứng từ có một thư mục riêng; mọi định dạng của cùng chứng từ nằm chung thư mục và dùng chung document ID. Layout B chỉ là biến thể PDF, không tạo document folder riêng. Streamlit THTAX Acceptance và CLI dùng chung `build_pack()`; Streamlit truyền danh sách loại được chọn vào builder, còn CLI không truyền danh sách thì giữ chế độ acceptance mặc định.

### Chạy bằng tham số

Ví dụ tạo 5 hóa đơn GTGT hợp lệ, kèm các mẫu lỗi và đóng gói ZIP:

```bash
python -m dataset_generator.cli --document-type vat_invoice --count 5 --seed 100 --include-negative --zip --output datasets/samples
```

Một số tham số thường dùng:

| Tham số | Ý nghĩa |
|---|---|
| `--document-type` | Loại chứng từ; mặc định `vat_invoice`, `all` tạo tất cả profile Supported – Core |
| `--count` | Số chứng từ hợp lệ cho mỗi loại |
| `--seed` | Seed để tái lập dữ liệu |
| `--output` | Thư mục đầu ra |
| `--include-negative` | Tạo thêm mẫu lỗi nghiệp vụ và file lỗi |
| `--zip` | Đóng gói thư mục kết quả thành ZIP |
| `--name` | Tên thư mục và file ZIP |
| `--allow-unverified` | Chỉ dành cho profile tương lai còn `needs_review`; không cần cho 8 loại Supported – Core hiện tại |

Ví dụ tạo các loại chứng từ đủ điều kiện:

```bash
python -m dataset_generator.cli --document-type all --count 3 --seed 100 --zip --output datasets/samples
```

Lệnh `all` tạo 8 loại đang có trạng thái `supported`; loại `non_tax_document` vẫn `planned` nên bị loại khỏi lựa chọn. Trạng thái Supported – Core xác nhận contract generator nội bộ, không đồng nghĩa chứng từ đã được phát hành hợp pháp hoặc XML đã được xác minh theo schema chính thức.

Kết quả mặc định được lưu dưới:

```text
datasets/
└── samples/
    └── thtax-dataset-seed100/
        ├── <document_id>/
        │   ├── canonical.json
        │   ├── ground_truth.json
        │   ├── manifest.json
        │   └── ...
        └── ...
```

## 7. Tạo dataset bằng Web UI

Khởi chạy Streamlit:

```bash
streamlit run generator/src/dataset_generator/web_app.py
```

Mở địa chỉ local được Streamlit hiển thị, thường là [http://localhost:8501](http://localhost:8501).

### Quy trình sử dụng

1. Mở tab **Tạo dữ liệu** và chọn công ty mẫu.
2. Chọn loại chứng từ được hỗ trợ. Mặc định là hóa đơn GTGT.
3. Chọn vai trò công ty trong hóa đơn: đầu vào hoặc đầu ra.
4. Chọn số lượng, seed và có tạo thêm mẫu lỗi hay không.
5. Nhấn **Tạo dataset**.
6. Tải **Full Dataset** để lưu cả dữ liệu nguồn và nhãn; hoặc tải **Upload Dataset** để lấy các file đầu vào dùng thử luồng tiếp nhận của hệ thống.

Web UI còn có:
- **Quản lý công ty:** thêm, lưu trữ/kích hoạt hoặc xóa hồ sơ công ty mẫu.
- **Kho dữ liệu:** xem batch đã tạo và xóa batch sau khi xác nhận.

Các công ty mặc định chỉ là hồ sơ giả lập để thử nghiệm giao diện, không phải khách hàng thật. Không đưa dữ liệu Pilot hoặc dữ liệu cá nhân thật vào kho synthetic này.

## 8. Các loại dữ liệu đầu ra

Tùy loại chứng từ và cấu hình, một bundle có thể bao gồm:

| Artifact | Mục đích |
|---|---|
| `invoice.pdf` / `document.pdf` | Bản thể hiện chứng từ giả lập |
| `document.xml` | Dữ liệu XML nội bộ phục vụ kiểm thử tích hợp, chưa mặc định là schema pháp lý |
| `canonical.json` | Dữ liệu chuẩn làm nguồn sinh các artifact |
| `ground_truth.json` | Nhãn kỳ vọng, giá trị hiển thị/chuẩn hóa và lỗi dự kiến |
| `manifest.json` | Định danh chứng từ, danh sách artifact, MIME type, kích thước và SHA-256 |
| `batch_manifest.json` | Thông tin tổng hợp ở cấp batch |

### Full Dataset và Upload Dataset

- **Full Dataset:** gồm file chứng từ, dữ liệu canonical, Ground Truth, manifest và các báo cáo/biến thể dữ liệu được sinh. Dùng cho kiểm thử, đối chiếu và đánh giá nội bộ.
- **Upload Dataset:** chỉ gồm các file đầu vào được chọn để thử nghiệm luồng upload; không chứa Ground Truth hoặc canonical labels, nhằm tránh làm lộ đáp án cho hệ thống được kiểm thử.

Chi tiết contract xem tại [docs/DATASET_EXPORT_CONTRACT.md](docs/DATASET_EXPORT_CONTRACT.md).

## 9. Kiểm thử và tái lập

Chạy test:

```bash
python -m pytest -v
```

Để tái lập một lần sinh dữ liệu, giữ nguyên:
- Phiên bản source code.
- Seed.
- Loại chứng từ.
- Số lượng.
- Cấu hình generator liên quan.

Seed giúp tái lập dữ liệu theo logic generator; không nên xem tên file hoặc mã tra cứu ngẫu nhiên là định danh nghiệp vụ ổn định. Dùng `document_id` và manifest để liên kết chứng từ với nhãn và artifact.

## 10. Tài liệu liên quan

- [Baseline pháp lý và schema](docs/LEGAL_AND_SCHEMA_BASELINE.md)
- [Contract XML, scenario và export](docs/DATASET_EXPORT_CONTRACT.md)

## 11. Nguyên tắc đóng góp

- Mọi thay đổi về trường hóa đơn phải có căn cứ pháp lý hoặc contract tích hợp được ghi nhận.
- Không tự ý biến trường có điều kiện thành trường bắt buộc cho mọi hóa đơn.
- Khi thay đổi canonical model, phải cập nhật exporter, Ground Truth, manifest và test liên quan.
- Không đưa dữ liệu doanh nghiệp/khách hàng thật hoặc batch dữ liệu lớn vào Git.
- Không đánh dấu XML hoặc loại chứng từ là đã xác minh nếu chưa có nguồn schema, phiên bản và kiểm thử chứng minh.

---

**Repository:** [Justhathanh/HKDN_Intel_tax_doc_G4_Dataset](https://github.com/Justhathanh/HKDN_Intel_tax_doc_G4_Dataset)  
**Mục đích:** tạo dữ liệu hóa đơn/chứng từ giả lập có kiểm soát để phục vụ phát triển và kiểm thử THTAX.
