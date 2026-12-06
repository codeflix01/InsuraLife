# Claim pre-check and consumer support — educational workflow

## Claim evidence checks
At claim submission the app identifies the policy, requested amount, hospital/issuer document, patient ID and event/issue dates. It checks the synthetic issuer ledger, extracts fields and compares those with the demonstration policy's term and amount. The app produces a PRE-CHECK result only: AUTO_CHECKS_PASSED, EVIDENCE_FOLLOW_UP, or EXCEPTION_REVIEW. None of those states means a real insurer approved, rejected, settled, or paid a claim.

## Why a claim may need more evidence
A blank upload or an unverified hospital source cannot justify an automated fraud accusation. The app requests accessible proof and explains the missing evidence. A suspicious altered document needs further investigation and a defensible record of the discrepancy. Medical necessity, policy exclusions, waiting periods, cashless authorization, bill admissibility and actual settlement require insurer-authorized data and appropriate processes.

## Automated decisions versus insurer authority
InsuraLife automatically performs configured source checks, risk-index updates, coverage-advisory decisions and claim triage for synthetic cases. The app does not issue insurance policies, change coverage, quote binding prices, settle real claims or perform legal underwriting. For an actual insurer integration, product rules and underwriting authority must be verified, operationalized, versioned and audited; exceptions should be reviewable.

## AI assistant and callback
The chatbot retrieves passages from approved local knowledge and contextual synthetic case summaries, using an optional local Ollama model for language generation. When there is not enough evidence it should say so. It may explain why a review was scheduled or which verification checks failed; it must not diagnose or guarantee a claim. The callback form stores a local support ticket. It does not place a phone call; production telephony would require a connected service, consent and a support workflow.
