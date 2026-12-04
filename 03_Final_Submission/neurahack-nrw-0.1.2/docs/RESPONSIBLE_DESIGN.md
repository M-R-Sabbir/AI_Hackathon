# Responsible-design note: human review boundaries (PDF §3, §10, §13.6, §15)

## What the platform does NOT do (PDF §3 "Must not")

| Must not | How it is enforced |
|---|---|
| Prove illegal use | There is no theft or fraud classifier. The `illegal_connection_review` work-order type has weight 0 in the hydraulic role. A test asserts that the words "theft", "illegal", "fraud", "confirmed leak" and "proven" never appear in generated text (`tests/test_intel.py::test_safe_wording`). |
| Change billing or service automatically | No endpoint writes to billing or service systems. A billing artifact only produces a *meter review* suggestion. |
| Control physical valves | No actuator integration exists. |
| Show high confidence on stale or missing data | Rule P2 caps confidence at 0.45 (stale) or 0.35 (offline) and sets review required. The global cap is 0.85. Fallback items have `confidence = null` and `review_required = true`. |

## Human decision points

1. **Dispatch.** `auto_dispatch` is always `false`. Crew suggestions are labelled "suggestion only – requires coordinator approval". Only a human `assign` action sends a case to a crew.
2. **Review-required cases.** If a case was flagged `review_required` when it was opened, `assign` is rejected (HTTP 422) until the human enters a **review note**. The note is stored in the audit trail.
3. **Escalate, reopen and note** all require a free-text note.
4. **Resolution codes** are chosen by a human: `leak_repaired`, `no_leak_found`, `false_positive_billing_artifact`, `false_positive_demand_surge`, `duplicate_reports_no_fault`, `data_feed_issue`, `referred_to_other_team`, `other`. False positives are documented this way (PDF §4, NRW analyst).
5. **Each item lists "What humans still decide".** Examples: "Approve or change the crew assignment", "Decide whether the report cluster reflects a real supply problem".

## Wording (PDF §15)

- Status labels are limited to "Suspected loss – needs verification", "Unusual pattern – needs verification" and "Monitor".
- Explanations come from templates and cite stored evidence fields only. No LLM is used, so no readings can be invented.
- The Bangla alert ends with "এটি সন্দেহজনক ক্ষতি — যাচাই প্রয়োজন; চূড়ান্ত সিদ্ধান্ত অপারেটরের।" (suspected loss, needs verification; the final decision belongs to the operator).

## Uncertainty is shown, not hidden

- Each queue item carries `confidence`, a `confidence_band`, `review_required` and caveats. It also has `data_freshness`: data clock, metrics-as-of, pressure feed status, last live time and rank basis.
- Conflicts are listed under "Where signals disagree". Alternatives (physical loss, metering or billing artifact, demand surge, data or feed problem) are each assessed with their basis.
- Generated data is labelled wherever it affects a conclusion.

## Known false-positive modes and limitations (PDF §15)

| Mode | Mitigation | Residual risk |
|---|---|---|
| Billing batch looks like a consumption spike | P3 artifact signature | A billing batch that also coincides with an inflow change would not match the signature |
| Heat or demand surge raises inflow | Demand-increase pattern, P5 multi-cause | A surge with an elevated night flow is ambiguous; human review is required |
| Viral or duplicated social-media posts | Dedup, clustering, viral-repetition flag, P4 verification-first | Paraphrased posts below the 0.75 similarity threshold count as separate incidents |
| Landmark ambiguity ("Mirpur" alone) | Flagged for review, not mapped | Unmapped reports do not raise any DMA's rank until a human maps them |
| Generated baseline | Labelled; temporal confidence capped at 0.75 | Thresholds are not validated on real data |
| Single-crew constraint | Capacity check at suggestion time and at assignment time | Shift times are not modelled beyond the availability status |

## Privacy

- Only synthetic IDs are used. Report text and coordinates are redacted from logs (`[redacted]`).
- Operator identity is a free-text, synthetic "role:name" actor string. There is no authentication, which is acceptable for a prototype and listed as a limitation.
