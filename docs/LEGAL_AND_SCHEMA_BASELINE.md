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

## Supported Core synthetic profiles (checked 30/12/2026)

The seven profiles below are **Supported – Core for synthetic generation and internal contract validation**. This status does not certify an official XML/XSD mapping, digital signature, tax-authority authentication code, or legal issuance. The generated PDF/XML are marked as synthetic.

| Document type | Bounded profile implemented | Scope boundary |
|---|---|---|
| Sales invoice | Sales invoice reference display `02/BH`, for the direct VAT method; seller, buyer when supplied, line items, invoice identity, payment method and total. | This is a bounded display profile, not a claim that `02/BH` applies to every seller or tax method. |
| Adjustment invoice | A linked adjustment to a VAT or sales invoice; original document ID/series/number/date; reason; increase/decrease direction; signed delta; post-adjustment total. | The batch must generate and retain a real source document. No standalone adjustment is treated as legally issued. |
| Replacement invoice | A linked replacement referencing the source invoice ID/series/number/date and reason; replacement total supersedes, not adds to, the source total. | The source and replacement remain separate logical documents. The generator does not assert all legal eligibility/procedure cases. |
| State-budget payment | Synthetic payment instruction profile based on model 02 / `C1-02/NS`, including payer, authorized payer, Treasury, receiving agency, payment method, payment-line codes and amounts. | This is a payment document, not a sales invoice. It does not simulate a bank/Treasury confirmation or proof of settlement. |
| Tax notice | Narrow profile for Tax Obligation Notice `01/NVT`, used by the Tax Department from tax period November 2026. | It does not represent every type of notice issued by tax authorities. |
| Fee receipt | Synthetic electronic fee/charge receipt using the `EBL02` identifier profile, receipt number, collector/payer, revenue type, amount and amount in words. | No real digital signature or tax-authority validation is generated. The display layout is a synthetic test rendering. |
| PIT withholding certificate | Synthetic `03/TNCN` profile with payer/withholding organization, individual identity, income period/type, taxable income, compulsory insurance, eligible charitable contributions and withheld tax. | No real digital signature is generated. Recipient tax code or citizen identity data are synthetic test values. |

The Registry `supported` + `in_mvp=true` state means the generator, canonical field contract, validation and package path are implemented for these bounded synthetic profiles. The independent flags `schema_verified=false`, `xml_schema_verified=false` and `digital_signature_created=false` remain authoritative.
## Official references added

- [Government Policy Portal — electronic certificate and receipt content under Decree 254 (16/07/2026)](https://xaydungchinhsach.chinhphu.vn/nhung-luu-y-khi-lap-chung-tu-dien-tu-119260716144542009.htm)
- [Circular 91/2026/TT-BTC — signed PDF on the Government portal](https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/7/91-btc.signed.pdf) — Appendix II, pages 37–38: certificate/receipt identifiers; Appendix V, page 78: reference display types.
- [Government portal record — Circular 91/2026/TT-BTC](https://vanban.chinhphu.vn/?classid=1&docid=219006&orggroupid=4&pageid=27160)
- [Government portal record — Decree 347/2025/NĐ-CP (Treasury administrative procedures)](https://vanban.chinhphu.vn/?classid=1&docid=216379&pageid=27160&typegroupid=4)
- [Tax Department notice — 01/NVT used from tax period November 2026 (published 15/12/2026)](https://khanhhoa.gdt.gov.vn/)

## Explicitly not claimed

- The repository does not contain authoritative XSD/message files for the seven profiles.
- `thtax-synthetic-internal-v1` is an internal interchange representation only.
- No real digital signature, tax-authority authentication code, bank confirmation or Treasury settlement is generated.
- The profiles do not claim to cover every legal variation, special case or administrative procedure.

Do not change `xml_schema_verified` to true until the authoritative schema artifact, source, version and validation tests are checked into the repository. Do not generate tax-authority codes or real signatures.
