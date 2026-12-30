# Legal and schema baseline (review required)

Last checked: 2026-12-30. This file is a research register, not a legal opinion.

## Confirmed references

| Instrument | Verified facts | Engineering implication |
|---|---|---|
| Nghị định 254/2026/NĐ-CP | Issued 30/06/2026; effective 01/07/2026; governs e-invoices/e-documents under the 2025 Tax Administration Law. | Use it as part of the current legal baseline. Article 10 fields must be reviewed against the full signed text before coding. |
| Thông tư 91/2026/TT-BTC | Issued 30/06/2026; effective 01/07/2026. | Review relevant provisions and annexes with Decree 254. |
| Quyết định 1233/QĐ-CT | Issued 27/08/2026; replaces QĐ1306/QĐ-CT; defines business data and transmission; transition accepts message versions 2.1.0 and 2.1.1, with 2.1.0 through 31/12/2026. | XML export must be version-profiled; do not hardcode one version as timeless. |

## Important invoice content to model

The published text of Decree 254 Article 10 identifies core invoice content including invoice name/form/series/number; seller and buyer identification; item name/unit/quantity/unit price/amount; VAT rate and tax totals; total payable; issue/signing timestamps; and tax authority code where applicable. Conditional fields must remain conditional, not universally required.

## Official references

- [Decree 254/2026/NĐ-CP — Government legal portal](https://vanban.chinhphu.vn/?classid=1&docid=218689&pageid=27160&typegroupid=4)
- [Circular 91/2026/TT-BTC — Government legal portal](https://vanban.chinhphu.vn/?classid=1&docid=219006&orggroupid=4&pageid=27160)
- [Decision 1233/QĐ-CT — text and annex reference](https://thuvienphapluat.vn/van-ban/Thue-Phi-Le-Phi/Quyet-dinh-1233-QD-CT-2026-thanh-phan-chua-du-lieu-nghiep-vu-hoa-don-chung-tu-dien-tu-722644.aspx)

## Verified document-specific references (30/12/2026)

| Document type | Reference confirmed | Implemented baseline in this branch | Remaining before Core |
|---|---|---|---|
| Sales invoice | Circular 91 Appendix V identifies display form 02/BH for sellers using the direct VAT method. | Generator now labels the reference form as 02/BH and retains seller, buyer, item and total data. | Full mandatory/conditional field matrix, authoritative XML mapping and template validation. |
| PIT withholding certificate | Decree 254 Article 23 lists the certificate identity, payer/payee details, income/payment period, taxable income, compulsory insurance, eligible charitable contributions and withheld tax. Circular 91 Appendix II identifies 03/TNCN; certificate series is six characters (CT + year + two letters) and its sequence is up to eight digits. | Generator now uses 03/TNCN, CT26AA-style series and an eight-digit sequence; the listed income/deduction/recipient fields are represented and structurally validated. | Official display template and digital-signature workflow are not implemented; conditional recipient identity/nationality cases still need full acceptance coverage. |
| Fee receipt | Decree 254 Article 23 lists receipt name/template/series/number, collector name and tax ID, revenue type, amount in numbers and words, issue date and digital signature. Circular 91 Appendix II defines EBL01/EBL02 template codes and five-character series; Appendix V lists CTT50 and 01/PLPĐT display types. | Generator uses an EBL02 reference code, YYTAA-style serial and an eight-digit receipt number; validates the number and maps collector tax ID. | Exact receipt subtype applicability, official visual template, digital signature and domain-specific fee catalog remain unverified. |
| Adjustment / replacement invoice | These remain invoice scenarios and must reference the original. The generator already records the original document ID and distinguishes signed adjustment deltas from replacement totals. | Root manifest and Ground Truth preserve the original/dependent link; adjustment and replacement are generated as separate documents. | Complete legal procedure/required wording, original eligibility, full amended/replacement cases and authoritative schema. |
| State-budget payment | This is a Treasury/payment document, not an invoice or fee receipt under the Decree 254 receipt list. | Generator carries payment date, Treasury account, chapter, sub-item, tax period and bank reference fields. | The governing Treasury instrument, official form and payment-code rules must be reviewed before Core. |
| Tax notice | Tax notices are authority-issued administrative documents with multiple notice subtypes, not one universal invoice schema. | Generator creates a clearly marked synthetic notice with issuer, taxpayer, notice reference, content and deadline. | Pin the notice subtype and the authority's exact legal form before schema promotion. |

The PIT and fee identifiers above are format-level corrections, not a claim that their PDF output is an official issued certificate or receipt. Every generated page remains explicitly marked as synthetic. No real digital signature or tax-authority code is generated.

## Official references added

- [Government Policy Portal — electronic certificate and receipt content under Decree 254 (16/07/2026)](https://xaydungchinhsach.chinhphu.vn/nhung-luu-y-khi-lap-chung-tu-dien-tu-119260716144542009.htm)
- [Circular 91/2026/TT-BTC — signed PDF on the Government portal](https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/7/91-btc.signed.pdf) — Appendix II, pages 37–38: certificate/receipt identifiers; Appendix V, page 78: reference display types.
- [Government portal record — Circular 91/2026/TT-BTC](https://vanban.chinhphu.vn/?classid=1&docid=219006&orggroupid=4&pageid=27160)

## Not yet approved

- Exact XSD/message files and complete XML element mapping for each supported invoice type.
- Exact THTAX Core mandatory fields and API contract version.
- Applicability of legacy standards to each specific invoice profile.
- Tax-rate rules and exceptions for the generated business scenarios.

Do not mark XML as legally/schema valid until the actual schema file, source, version and validation tests are checked into the repository. Do not generate tax authority codes or signatures.
