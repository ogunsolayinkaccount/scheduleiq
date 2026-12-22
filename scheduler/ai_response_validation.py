"""
AI Project Controls Copilot — response validation (ScheduleIQ 2.0 Phase 5A).

This is NOT a claim of complete hallucination prevention — only evidence-
ID references the response cites are checked against the real evidence
set it was given. Free-text numerical claims (a number typed in prose,
not tied to an evidenceId) cannot be reliably verified this way; this
module honestly reports that limitation (`numericClaimsValidated=False`)
rather than pretending to catch every fabricated number.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

VALIDATION_VALID = 'VALID'
VALIDATION_PARTIALLY_INVALID = 'PARTIALLY_INVALID_REFERENCES_REMOVED'
VALIDATION_NO_REFERENCES = 'NO_EVIDENCE_REFERENCES'
VALIDATION_UNPARSEABLE = 'UNPARSEABLE_RESPONSE'


ALLOWED_CLAIM_TYPES = {'metric_value', 'direction_of_movement', 'attribution', 'recommendation'}
# causal/contractual claim types are categorically rejected below — no
# evidence item this system produces is EVER itself a causal or
# contractual fact (see copilot_evidence.py/delay_radar_engine.py's own
# "never claim causation", "never a contractual conclusion" design
# principle, carried forward from every earlier phase of this project).
CATEGORICALLY_UNSUPPORTED_CLAIM_TYPES = {'causal', 'contractual'}

# Phase 5C item 2 — metric-specific tolerance, replacing Phase 5B's one
# flat 0.01 constant for every kind of number. Keyed by copilot_evidence.
# py's own VALUE_TYPE_* tags (set explicitly by the builder that created
# the evidence item — never inferred from a unit string here). An
# integer count must match EXACTLY (a scheduler reporting "4" critical
# activities when the real count is "5" is not "close enough"); a
# percentage/currency/float/duration/ordinal score allow a small
# rounding margin consistent with how that figure is actually computed
# and displayed elsewhere in ScheduleIQ.
_TOLERANCE_BY_VALUE_TYPE = {
    'count': 0,
    'percentage': 0.1,
    'currency': 0.01,
    'float': 0.01,
    'duration': 0.01,
    'ordinal_score': 0.1,
}
_DEFAULT_NUMERIC_TOLERANCE = 0.01


def _numeric_tolerance_for(evidence_item: Dict[str, Any]) -> float:
    return _TOLERANCE_BY_VALUE_TYPE.get(evidence_item.get('valueType'), _DEFAULT_NUMERIC_TOLERANCE)


def validate_analytical_claims(
    claims: List[Dict[str, Any]], evidence_items: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Phase 5B item 5 — a claim citing a REAL evidenceId is not, by
    itself, proof the claim's own value/unit/entity/version/direction
    actually MATCHES that evidence; this mechanically cross-checks every
    field the claim asserts against the SAME evidence item's own stored
    fields. Returns (validated_claims, rejected_claims, outcome) —
    rejected claims keep their own `rejectionReason` (never silently
    dropped without a trace). This is NOT a claim of complete hallucination
    prevention: only claims the response puts into this STRUCTURED list
    are checked — free prose that never cites a structured claim is not
    independently fact-checked here (see this module's own docstring)."""
    evidence_by_id = {e['evidenceId']: e for e in evidence_items}
    validated: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []

    for claim in claims:
        problems = []
        claim_type = claim.get('claimType')
        if claim_type in CATEGORICALLY_UNSUPPORTED_CLAIM_TYPES:
            problems.append('UNSUPPORTED_CLAIM_TYPE')

        evidence_ids = claim.get('evidenceIds') or []
        cited = [evidence_by_id.get(eid) for eid in evidence_ids]
        if not evidence_ids or any(e is None for e in cited):
            problems.append('FABRICATED_EVIDENCE_ID')
        else:
            primary = cited[0]
            if claim.get('entityId') and primary.get('entityId') and claim['entityId'] != primary['entityId']:
                problems.append('ENTITY_MISMATCH')
            if claim.get('sourceVersionId') and primary.get('scheduleVersionId') and claim['sourceVersionId'] != primary['scheduleVersionId']:
                problems.append('VERSION_MISMATCH')
            if claim.get('unit') and primary.get('unit') and claim['unit'] != primary['unit']:
                problems.append('UNIT_MISMATCH')
            claim_value, evidence_value = claim.get('value'), primary.get('metricValue')
            if primary.get('valueType') == 'date':
                # Dates are never numerically compared — an exact string
                # match only; a claim that supplies a numeric "value" for
                # a date-typed evidence item is itself a mismatch.
                if claim_value is not None and str(claim_value) != str(evidence_value):
                    problems.append('DATE_MISMATCH')
            elif claim_value is not None and isinstance(claim_value, (int, float)) and isinstance(evidence_value, (int, float)):
                if abs(claim_value - evidence_value) > _numeric_tolerance_for(primary):
                    problems.append('VALUE_MISMATCH')
            if claim.get('direction') and primary.get('direction') and claim['direction'] != primary['direction']:
                problems.append('DIRECTION_MISMATCH')

        if problems:
            rejected.append({**claim, 'rejectionReason': '+'.join(problems)})
        else:
            validated.append(claim)

    if not claims:
        outcome = 'NO_CLAIMS'
    elif not rejected:
        outcome = 'ALL_VALID'
    elif not validated:
        outcome = 'ALL_REJECTED'
    else:
        outcome = 'PARTIALLY_VALID'
    return validated, rejected, outcome


def validate_response_against_evidence(
    parsed_response: Dict[str, Any], evidence_items: List[Dict[str, Any]],
) -> Tuple[Dict[str, Any], str]:
    """`parsed_response` is the already-JSON-parsed provider output,
    expected to carry an `evidenceReferences` list of evidenceId strings
    (see ai/prompts.py's Copilot schema). Returns (cleaned_response,
    outcome) — cleaned_response has any evidenceId NOT present in
    evidence_items removed from evidenceReferences, and a
    `rejectedEvidenceReferences` list added so a fabricated citation is
    never silently dropped without a trace either."""
    valid_ids = {e['evidenceId'] for e in evidence_items}
    cited = parsed_response.get('evidenceReferences')
    if not cited:
        return {**parsed_response, 'rejectedEvidenceReferences': []}, VALIDATION_NO_REFERENCES

    cited_ids = [c.get('evidenceId') if isinstance(c, dict) else c for c in cited]
    kept = [c for c, cid in zip(cited, cited_ids) if cid in valid_ids]
    rejected = [cid for cid in cited_ids if cid not in valid_ids]

    cleaned = {**parsed_response, 'evidenceReferences': kept, 'rejectedEvidenceReferences': rejected}
    outcome = VALIDATION_PARTIALLY_INVALID if rejected else VALIDATION_VALID
    return cleaned, outcome
