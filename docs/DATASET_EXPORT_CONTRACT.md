# Dataset Generator — XML, Scenario and Export Contract

## 1. Canonical source

PDF, XML and Ground Truth are generated from the same per-document `canonical.json`.
The XML currently uses `thtax-synthetic-internal-v1`: it is well-formed XML for parser/integration testing, **not** a verified Vietnamese tax XML schema. Keep `xml_schema_verified=false` and `xml_schema_version=null` until an authoritative schema/version has been reviewed.

## 2. Full Dataset ZIP — public Acceptance Contract

The downloadable Full Dataset ZIP must extract to exactly this top-level layout:

```text
dataset/
├── documents/
│   └── <document_type><NNN>/
│       ├── <same-folder-name>.pdf
│       ├── <same-folder-name>_scan.pdf       # when generated
│       ├── <same-folder-name>.jpg            # when generated
│       ├── <same-folder-name>.png            # when generated
│       ├── <same-folder-name>.xml
│       └── relationship.json                 # adjustment/replacement only
├── mixed/
│   └── mixed<NNN>/
│       ├── mixed<NNN>.pdf
│       └── manifest.json
├── duplicate/
│   └── DUP-<NNN>/
│       ├── DUP-<NNN>.<pdf|jpg|png>
│       └── relationship.json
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

### Required packaging rules

1. The ZIP contains one `dataset/` root directory. No additional wrapper directory is allowed.
2. Every logical document has its own folder directly under `dataset/documents/`.
3. Every invoice/document folder uses a semantic type prefix followed by exactly three random-looking digits generated deterministically from the dataset seed. The code is unique within its type in one dataset; no `__2`, `-2`, role suffix, or other collision suffix is permitted. Examples: `tax_invoice467/`, `sales_invoice119/`, `adjustment_invoice284/`, `replacement_invoice468/`, `pit_withholding324/`, `fee_receipt555/`, `state_budget_payment065/`, `tax_notice996/`. THTAX Acceptance IDs are deterministically allocated from the supplied seed; regular batch generation allocates random codes and retries on collisions.
4. PDF, scan PDF, JPG, PNG and XML representations of one document stay together in that document folder. Omit formats that were not generated; do not create empty placeholders.
5. Page images are stored directly in the document folder. The first page uses the base stem; additional pages use `_page_NN`.
6. Adjustment and replacement folders contain a `relationship.json` that resolves the source document ID and scenario relationship.
7. Every mixed sample has its own folder and `manifest.json`.
8. Every duplicate artifact has a unique sequential ID and matching folder/file name (`DUP-001/` containing `DUP-001.pdf`, then `DUP-002/`, etc.) plus `relationship.json`. IDs must not collide within a dataset. The duplicate bytes intentionally match the referenced source artifact so THTAX can test duplicate detection; uniqueness applies to the duplicate fixture ID, folder and archive path, not its content hash.
9. `ground_truth/` contains exactly the five catalog files shown above. Per-document canonical and Ground Truth source files are internal generation artifacts and are not copied into the public ZIP.
10. The dataset root contains exactly `manifest.json`, `dataset_index.csv` and `validation_report.json`.
11. Root manifest paths, index paths, Ground Truth references, relationship references and SHA-256 inventory must resolve to the artifacts actually present in the ZIP.
12. The ZIP must be validated against this structure before it is made available for download.

The local generation workspace may retain canonical JSON, per-document manifests, page maps, intermediate snapshots and quality reports. These internal files must not silently expand the public Full Dataset ZIP contract.

## 3. Per-document internal artifacts

Each internal document bundle retains:
- `canonical.json` as the source of truth.
- PDF and XML rendered from the canonical record.
- `ground_truth.json`, per-document `manifest.json`, and page mapping metadata where applicable.
- Optional scan and page-image derivatives.

Internal manifests record artifact path, MIME type, byte size and SHA-256. They also record XML format, well-formedness, schema-verification state and canonical-source relationship.

## 4. Adjustment and replacement scenarios

Adjustment documents can be generated with either an original VAT invoice or an original Sales Invoice in the same Batch. Replacement scenarios currently continue to use an original VAT invoice:
- `scenario_id` groups the pair.
- Original invoice has role `original`.
- Related document has role `adjustment` or `replacement` and points to the original using `references_document_id`.
- Adjustment stores an absolute adjustment amount plus a signed business delta. Expected final total is original total plus signed delta.
- Replacement stores the replacement total. Expected final total equals the replacement total; the original is superseded and is not added to it.

The public `relationship.json` preserves the relationship needed to resolve these scenarios. These are synthetic scenario semantics for testing relationships and calculations, not a claim of legal compliance.

## 5. Upload Dataset

Upload Dataset is a separate clean-input archive. It extracts to one `inputs/` directory plus a sanitized root `manifest.json`:

```text
inputs/
├── <document-id>/
│   ├── <document-id>.pdf
│   ├── <document-id>_scan.pdf
│   ├── <document-id>.jpg
│   ├── <document-id>.png
│   └── <document-id>.xml
└── <other-document-id>/
    └── <other-document-id>.<ext>
manifest.json
```

All generated representations of the same logical document must be grouped in the same folder. The folder name is the stable document ID; artifact stems use that same ID (`<id>.pdf`, `<id>-layout-b.pdf`, `<id>_scan.pdf`, `<id>.jpg`, `<id>.png`, `<id>.xml`). The only permitted filename suffixes are `-layout-b`, `_scan`, and `_page_NN` for additional page images. Alternative layouts that cannot share the same extension remain in the same logical document folder as named variants, not separate document IDs. Related and duplicate documents retain explicit relationships in the sanitized manifest. Never flatten the archive into `SAMPLE-xxxxx.ext` files.

Upload ZIP excludes canonical JSON, Ground Truth, answer labels, validation reports, per-document manifests, and generated derivatives that are not intended as system inputs. Its manifest contains stable IDs, grouped input paths, byte sizes, SHA-256 hashes and relationship references only; it must not expose expected field values, classification labels or validation outcomes.

Every input artifact must be byte-identical to its counterpart in the Full Dataset. Use Upload Dataset as system input and Full Dataset as the evaluation reference.

## 6. Scope labels

Registry status describes generator and internal contract support. The seven bounded synthetic profiles promoted to Supported – Core must pass canonical field validation, domain checks, PDF/XML rendering, Ground Truth consistency and package-integrity tests. `schema_verified=false`, `xml_schema_verified=false` and `digital_signature_created=false` remain independent: Supported – Core does not mean official tax XML, digital signature or legal issuance.

## 7. Local dataset cleanup

The **Kho dữ liệu** tab provides per-batch and multi-batch deletion after explicit confirmation. It removes only selected batch directories and adjacent Full Dataset/Upload Dataset ZIP files, with path validation inside `datasets/companies/`. The **Quản lý công ty** tab supports permanent deletion of a company profile and its local storage after explicit confirmation. These actions do not delete Git history or external copies already downloaded by users.
