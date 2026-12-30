# THTAX Acceptance Dataset Specification

## 1. Purpose

The THTAX Acceptance profile produces a reproducible set of synthetic input files and expected outcomes for testing the THTAX document-ingestion and document-processing pipeline.

It must support two distinct activities:

- **System input:** upload the clean archive without expected values or labels.
- **Evaluation:** compare THTAX results with the Full Dataset's Ground Truth and acceptance metadata.

Do not use the Full Dataset as the upload input. Doing so risks exposing expected values to the system under test.

## 2. Input contract to cover

The acceptance profile must be aligned with the THTAX repository's current input contract. The current target boundary is:

- PDF, JPG, PNG and XML inputs.
- Maximum file size: 20 MiB.
- Maximum PDF length: 30 pages.
- Incoming and outgoing business documents.
- Single-document and multi-artifact/related-document cases.

The THTAX repository is the source of truth for limits and runtime behavior. If its contract changes, update this specification and the THTAX profile together. Do not silently assume that an unverified XML structure is an official tax XML schema.


The current THTAX upload contract accepts `.pdf`, `.jpg`, `.jpeg`, `.png` and `.xml`; the maximum file size is 20 MiB and the maximum PDF length is 30 pages. The boundary is inclusive: exactly 20 MiB and exactly 30 pages are within the configured limits; 20 MiB + 1 byte and 31 pages must be rejected. The acceptance pack records these values in its manifest. Current upload/safety error labels include `empty_file`, `file_too_large`, `unsupported_format`, `too_many_pages`, `password_protected`, `corrupt_file` and `unsafe_xml`. Keep these expected codes synchronized with the THTAX safety implementation.

The current XML mapping identifier is `tct-hdon-v1`. This identifies the parser mapping used by the test profile; it does not certify the XML as an official, legally verified tax schema.

## 3. Explicit Core type selection and modalities

The Streamlit THTAX Acceptance page must expose a multi-select of registry entries whose status is `supported`, equivalent to the General page. The user explicitly selects document types and the count per type/direction; the generator must not randomly choose which document types appear.

For every selected non-VAT Core type, create each logical document from one canonical record and export all three input modalities into its own document folder:

- `<document-id>.pdf`
- `<document-id>.png`
- `<document-id>.xml`

The three artifacts must share the same document ID, canonical values and Ground Truth. Generate both incoming and outgoing examples against the selected company's tax identity. VAT Invoice is generated only when selected; it includes PDF, PNG, XML plus its scan/layout variants and VAT-specific acceptance cases.

For extended profiles, XML is an internal synthetic interchange representation with `schema_verified=false`. It is not an official tax XML schema and must not be represented as guaranteed parser-compatible with the current THTAX XML mapping.

## 4. Required scenario matrix

| Dimension | Required sample cases | Expected label |
|---|---|---|
| Valid PDF | At least two representative layouts; incoming and outgoing | Extract |
| Valid XML | Well-formed supported internal interchange example | Extract |
| Valid image | JPG and PNG examples | Extract |
| Scan/degraded input | Rasterized or degraded document image/PDF | Extract or review, according to quality |
| Related artifacts | PDF and XML for one canonical document | One logical document / related artifacts |
| Duplicate | Byte-identical or logically duplicate input | Duplicate detection |
| Entity mismatch | Company/tax identifier inconsistent with selected context | Flag or review; exact behavior follows THTAX contract |
| Missing critical field | One controlled missing-field case per critical field category | Validation failure or review |
| Invalid field format | Invalid tax identifier, date, invoice number/series or amount representation | Validation failure or review |
| Arithmetic inconsistency | Item/subtotal/tax/total mismatch | Validation failure or review |
| Unknown document | Non-target document | Unknown / review |
| Mixed document | File containing different document types or unrelated pages | Review / split only if THTAX supports it |
| Malformed input | Empty or malformed PDF/XML/image | Reject or quarantine |
| Unsafe XML | External-entity/DTD fixture | Reject safely; never resolve external entities |
| Encrypted PDF | Password-protected PDF | Reject or review, matching THTAX behavior |
| Boundary files | Exactly-at-limit and just-over-limit size/page cases | Accept boundary; reject over-limit |
| Oversized PDF | More than 20 MiB | Reject |
| Overlong PDF | More than 30 pages | Reject |

Where a behavior is not implemented by THTAX, label the case as a known gap or excluded acceptance case. Do not write an expected result that the application does not guarantee.

## 4. Critical field Ground Truth

For invoice extraction, Ground Truth must include at least the critical fields expected by the current THTAX acceptance contract:

- Seller tax identifier.
- Invoice number.
- Invoice series.
- Issue date.
- Gross total.

Where present and supported, include buyer tax identifier, seller/buyer name and address, item descriptions, quantities, unit prices, line amounts, subtotal, tax rate, tax amount, currency and payment method.

Keep three evaluation levels separate:

1. **Field-level correctness:** whether each extracted field matches its normalized expected value.
2. **Document-level correctness:** whether all required/critical fields and cross-field relationships are correct for the document.
3. **Workflow-level outcome:** whether THTAX classified, accepted, flagged, rejected, deduplicated or routed the input as expected.

A document must not be considered fully correct merely because one or two fields match. Conversely, a document-level failure must not hide which individual fields were correct.

## 5. Required Ground Truth structure

Each sample must have a stable sample ID and, at minimum:

- Relative input path and SHA-256.
- Document type expected by the dataset.
- Scenario/case ID and tags.
- Expected processing outcome.
- Direction and relationship metadata where applicable.
- Field-level expected values for extraction cases.
- Expected validation/error codes for negative cases.
- Intentional wrong values and the correct value for controlled corruption.
- Related sample/document IDs for duplicate and original/adjustment/replacement scenarios.

Ground Truth must be generated from the canonical source, not re-read from the rendered PDF or XML. A controlled invalid sample must preserve both the original canonical truth and the mutation applied to the input artifact.

## 6. Package contract

The Full Dataset must include:

- All input artifacts.
- `expected.csv` or an equivalent structured Ground Truth file.
- Per-document canonical data where applicable.
- A dataset manifest with profile version, generator version, seed and configuration.
- SHA-256 for every artifact.
- A validation report with per-check results and sample counts.
- A case index that explains the intended test scenario.

The clean Upload Dataset must include only the input files. It must exclude `expected.csv`, canonical data, manifests, validation reports and other answer-key material.

## 7. Acceptance quality gates

The THTAX pack is eligible for an acceptance run only if:

- Every input file is listed exactly once in the sample index.
- Every listed path exists and is inside the dataset root.
- Every file hash matches the manifest.
- Every extraction sample has all required critical Ground Truth fields.
- Every negative sample identifies the expected error/outcome and all intentional mutations.
- Duplicate and related-artifact relationships resolve to existing sample IDs.
- No unverified document type is mislabeled as verified.
- The clean Upload Dataset contains no label/answer-key files.
- Re-running the same profile, seed, configuration and generator version reproduces the same logical sample set and expected values.
- The validation report has no failed blocking checks.

## 8. Acceptance evidence

For each THTAX acceptance run, retain:

- Dataset profile/version and generator commit/version.
- Batch seed and configuration.
- Full Dataset and clean Upload Dataset identifiers/checksums.
- THTAX build/commit under test.
- Test run result per sample ID.
- Field-level and document-level metrics.
- Workflow outcome comparison.
- Failed cases, known gaps and approved exceptions.

This makes an acceptance result traceable to both the exact input data and the exact application version.

## 9. Synthetic-data restrictions

All records are synthetic and are for software testing only. They are not real tax documents and have no legal value. Unverified internal XML must be explicitly described as an internal test format, not an officially verified tax XML schema. Never include real taxpayer data, real signatures or fabricated official verification marks.
