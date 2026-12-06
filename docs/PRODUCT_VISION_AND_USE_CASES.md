# InsuraLife — Product Vision & Real-World Use Cases

**InsuraLife: A Trust-First, Autonomous AI Health Insurance Companion**

## Core Vision
Traditional insurance websites focus on one-time comparison or checkout. InsuraLife addresses the longitudinal relationship between a person's changing health and their insurance protection:

**Trusted Health Evidence + Longitudinal Risk Intelligence + Dynamic Coverage Guidance + Autonomous Agentic Workflows**

**Operating Principle:** *The customer provides information, consent, and decisions. Coordinated AI agents handle the operational complexity—while respecting legally required external insurer, laboratory, and clinical authorities.*

---

## Core Real-World Use Cases Implemented
1. **New Cardiac Event (Flagship Longitudinal Journey):** A policyholder with existing coverage (e.g., ₹1L / ₹10L) uploads verified baseline evidence, later experiences a cardiac event, uploads hospital discharge documentation, and sees an explainable comparison against their **immutable original baseline**, coverage-gap modeling, renewal-only rule enforcement, and transparent financial impact—without automatic policy cancellation, premium hikes, or backdated cover promises.
2. **Seven-Page Metropolis Laboratory Report:** Open-world multi-page extraction across CBC, differential absolute counts (mixed `x10^3/uL` vs `cells/cu.mm` reconciled cleanly with zero false `LOW` alerts), serum biochemistry, ESR/malaria, Widal serology, urine microscopy, and Page 7 explanatory-notes filtering—separating **Document Readability** from **Independent Issuer Provenance**.
3. **Unfamiliar International Laboratory:** Open-world extraction of unseen layouts (e.g., UK NHS clinical pathology report) without lab-name whitelists, cleanly reporting `ISSUER_NOT_INDEPENDENTLY_VERIFIED` when no live provenance API exists.
4. **Sonography / Radiology Written Narratives:** Extracts examination type, anatomical findings, and radiologist impressions while explicitly stating that raw medical image interpretation requires validated modality-specific models.
5. **Existing Policy Auto-Extraction & Linking:** Customer uploads an existing policy PDF/DOCX; the Policy Agent automatically extracts insurer, policy number, sum insured, annual premium, dates, waiting periods, deductible, co-pay, and exclusions, saving provisionally as `DECLARED_POLICY_NOT_PROVIDER_VERIFIED` until an authorized provider confirms.
6. **InsuraFinance Affordability & OOP Modeling:** Exact `Decimal`-based calculation of premiums, deductibles, co-pay, and out-of-pocket exposure across sample hospitalization bills with disclosed assumptions and IRDAI rulebook references.
7. **Claims Assistance & Packet Preparation:** Auto-extracts documented hospital bill totals and discharge evidence, checks completeness against active policy terms, flags missing items, and prepares a submission draft—never fabricating claim settlement or denial.
8. **InsuraBot Customer Agent:** Evidence-grounded hybrid RAG + authenticated customer read tools + confirmation-gated write tools + persisted history + EN/HI/MR support + honest browser/server voice fallback.
