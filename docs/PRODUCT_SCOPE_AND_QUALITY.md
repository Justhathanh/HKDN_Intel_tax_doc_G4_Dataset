# Product Scope and Dataset Quality

## 1. Product definition

This repository is a **general-purpose synthetic invoice and tax-document dataset generator**. It serves software teams, accounting-product teams, integrators, educators and research projects that need controlled, reproducible document data.

THTAX is a first-class consumer of this repository, but it is not the only consumer. The product must therefore provide:

- A general dataset workflow that is independent of any one application.
- A versioned THTAX acceptance profile built on the same document models and generators.
- Explicit extension points for additional document types, schemas, layouts and export formats.

The repository generates synthetic data only. Generated documents must be visibly identified as synthetic and must not imitate real signatures, official approval marks, tax-authority codes or other evidence of legal issuance.

## 2. Product modes

### General Dataset

The user configures a dataset for an arbitrary downstream project:

- Document types and an independent requested count for each type.
- Incoming, outgoing or mixed business direction where the selected type supports it.
- Valid and invalid sample counts, configured per type.
- Controlled error categories and scenario combinations.
- Company, buyer, item-count, date and amount diversity.
- Document relationships, such as an original invoice and its adjustment/replacement.
- Output artifacts and formats that are actually supported by the selected document type.
- Seed, template and generator version for reproducibility.

### THTAX Acceptance

A curated, versioned profile for testing and accepting the THTAX ingestion and document-processing pipeline. It uses the same canonical models and generators as General Dataset, but pins:

- The THTAX input contract and supported file limits.
- Required document types, formats and representative layouts.
- Critical extraction fields and document-level expected outcomes.
- Business-rule, duplicate, entity-mismatch, relationship and invalid-file scenarios.
- A clean upload archive separated from expected values and evaluation metadata.

The THTAX profile must not become a separate generator implementation. It is a deterministic configuration and acceptance suite over shared capabilities.

## 3. User workflow

1. Select a profile: General Dataset or THTAX Acceptance.
2. Select supported document types. Show generator availability and schema/legal verification as separate statuses.
3. Set a count for each document type; show valid, invalid and relationship-generated counts separately.
4. Configure controlled scenarios, including missing fields, invalid formats, business-rule violations, calculation inconsistencies, duplicates and ambiguous/unknown documents.
5. Configure diversity: parties, items, dates, currency/amount ranges, tax rates, layouts and direction.
6. Preview the planned batch and representative samples.
7. Run pre-generation configuration validation.
8. Generate the batch, run artifact and Ground Truth consistency checks, then display a validation report.
9. Export either a Full Dataset or a clean Input/Upload Dataset. Never include labels in the clean input archive.

The UI should not advertise an option as available when its generator or renderer is not implemented. Unsupported combinations must be disabled with a reason, not silently skipped.

## 4. Quality architecture

Use one canonical document instance as the source of truth:

`Configuration -> Registry -> Canonical Model -> Scenario Mutation -> Domain Validation -> Renderers -> Ground Truth -> Manifest -> QA -> Export`

Responsibilities:

- **Registry/catalog:** document identity, category, field contract, generator capability and verification status.
- **Canonical models:** normalized business data independent of PDF layout or output serialization.
- **Generators/scenarios:** deterministic valid data and explicitly named invalid mutations.
- **Domain validation:** field constraints, arithmetic, relationships and cross-field consistency.
- **Renderers/exporters:** supported representations derived from the same canonical instance.
- **Ground Truth:** document-level labels and field-level expected values derived from canonical data, plus intentional error annotations.
- **Manifest/QA:** stable IDs, configuration/version lineage, file hashes, validation results and sample counts.
- **Profiles:** reusable General or project-specific configuration; never duplicate domain generation logic.

Do not conflate these statuses:

- Generator capability: planned, in progress, available or unsupported.
- Schema/legal verification: verified, needs review or not applicable.
- Dataset profile eligibility: general-only, THTAX acceptance, or excluded.

A document type must not be presented as legally verified just because a generator can produce a plausible-looking file.

## 5. Dataset quality gates

A batch is eligible for acceptance use only when all applicable gates pass:

1. **Coverage:** every generated input file maps to exactly one stable sample/document ID and one manifest record.
2. **Ground Truth:** every extraction sample has field-level expected values; every classification or rejection sample has an expected document type and expected outcome.
3. **Consistency:** canonical data, rendered output, Ground Truth and manifests refer to the same document identity and values.
4. **Business correctness:** arithmetic, required fields, conditional fields and document relationships pass the relevant domain rules.
5. **Negative-case isolation:** each invalid sample has an explicit error label. Single-error cases isolate one failure; compound-error cases list every intentional defect.
6. **Reproducibility:** the same seed, profile, configuration and generator version produce the same logical samples and expected values.
7. **Integrity:** every artifact has a SHA-256 checksum; missing, unexpected or modified files fail validation.
8. **No label leakage:** the Upload archive contains only selected input artifacts plus one sanitized root `manifest.json`. That manifest may expose stable IDs, relative paths, hashes and relationship references; it must not expose Ground Truth, canonical JSON, expected field values, classification labels, validation reports or answer keys.
9. **Scope honesty:** unverified document types and unverified interchange schemas remain visibly marked and cannot silently enter a verified acceptance baseline.
10. **Synthetic safety:** sample identities and documents are synthetic; there are no real personal/company secrets, real signatures or official approval indicators.

A generated file count alone is not a quality metric. A smaller, fully labeled and validated dataset is preferable to a large collection with uncertain expected results.

## 6. Required package outputs

### Full Dataset

Must include:

- Input files and supported derivatives.
- Canonical data and per-document Ground Truth.
- Per-document manifests and a batch manifest.
- A machine-readable validation report.
- Dataset profile, configuration, seed and generator version.
- A human-readable README describing intended use, known limitations and sample composition.

### Clean Input/Upload Dataset

Must include only input artifacts intended for the downstream system. It must not contain Ground Truth, canonical JSON, labels, manifests or validation reports.

The Full Dataset remains the evaluation reference. The Upload Dataset contains selected input artifacts and a sanitized root manifest for stable ID/hash/relationship mapping; it excludes canonical values, Ground Truth and evaluation labels. It is the package to feed into the system under test.

## 7. Implementation sequence

### Phase 1 — Trustworthy THTAX acceptance baseline

- Strengthen the THTAX pack's sample metadata, field-level labels, integrity checks and validation report.
- Separate valid, review-required, duplicate and reject/quarantine scenarios.
- Add deterministic tests for manifest coverage, hashes, expected values and clean-archive isolation.
- Document the exact relationship between sample cases and the THTAX input contract.

### Phase 2 — General Dataset configuration

- Add per-document-type counts.
- Add per-type valid/invalid counts and explicit scenario selection.
- Add mixed direction and supported diversity settings.
- Add pre-generation preview and configuration validation.
- Keep the existing CLI API backward compatible where possible.

### Phase 3 — Dataset management and extensibility

- Save/reload reusable configuration templates.
- Browse, compare and re-export batches.
- Add a document type only after its schema, generator, renderer, Ground Truth and tests pass the promotion gate.
- Add new output formats only when they can be generated consistently from canonical data.

## 8. Out of scope

This repository owns synthetic document and dataset generation, validation, Ground Truth, manifests and export. It does not own the downstream application's ingestion, access control, workflow or processing implementation.
