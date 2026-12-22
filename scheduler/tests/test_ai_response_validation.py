from django.test import SimpleTestCase

from scheduler.ai_response_validation import (
    VALIDATION_NO_REFERENCES, VALIDATION_PARTIALLY_INVALID, VALIDATION_VALID,
    validate_analytical_claims, validate_response_against_evidence,
)

_EVIDENCE = [
    {'evidenceId': 'delay_radar:0', 'sourceModule': 'delay_radar', 'metricName': 'totalActiveWarnings'},
    {'evidenceId': 'quality_gate:0', 'sourceModule': 'quality_gate', 'metricName': 'overallQualityScore'},
]


class ValidateResponseAgainstEvidenceTests(SimpleTestCase):
    def test_valid_references_pass_through_unchanged(self):
        response = {'answer': 'x', 'evidenceReferences': [{'evidenceId': 'delay_radar:0', 'note': 'y'}]}
        cleaned, outcome = validate_response_against_evidence(response, _EVIDENCE)
        self.assertEqual(outcome, VALIDATION_VALID)
        self.assertEqual(len(cleaned['evidenceReferences']), 1)
        self.assertEqual(cleaned['rejectedEvidenceReferences'], [])

    def test_fabricated_evidence_id_is_stripped_and_flagged(self):
        response = {'answer': 'x', 'evidenceReferences': [
            {'evidenceId': 'delay_radar:0', 'note': 'real'},
            {'evidenceId': 'delay_radar:999', 'note': 'fabricated'},
        ]}
        cleaned, outcome = validate_response_against_evidence(response, _EVIDENCE)
        self.assertEqual(outcome, VALIDATION_PARTIALLY_INVALID)
        self.assertEqual(len(cleaned['evidenceReferences']), 1)
        self.assertEqual(cleaned['evidenceReferences'][0]['evidenceId'], 'delay_radar:0')
        self.assertEqual(cleaned['rejectedEvidenceReferences'], ['delay_radar:999'])

    def test_no_references_supplied_is_distinguished_from_invalid(self):
        cleaned, outcome = validate_response_against_evidence({'answer': 'x'}, _EVIDENCE)
        self.assertEqual(outcome, VALIDATION_NO_REFERENCES)
        self.assertEqual(cleaned['rejectedEvidenceReferences'], [])

    def test_bare_string_evidence_ids_are_also_supported(self):
        response = {'answer': 'x', 'evidenceReferences': ['delay_radar:0', 'quality_gate:999']}
        cleaned, outcome = validate_response_against_evidence(response, _EVIDENCE)
        self.assertEqual(outcome, VALIDATION_PARTIALLY_INVALID)
        self.assertEqual(cleaned['evidenceReferences'], ['delay_radar:0'])
        self.assertEqual(cleaned['rejectedEvidenceReferences'], ['quality_gate:999'])

    def test_every_evidence_id_fabricated_still_never_crashes(self):
        response = {'answer': 'x', 'evidenceReferences': [{'evidenceId': 'nope:0'}]}
        cleaned, outcome = validate_response_against_evidence(response, _EVIDENCE)
        self.assertEqual(outcome, VALIDATION_PARTIALLY_INVALID)
        self.assertEqual(cleaned['evidenceReferences'], [])


_RICH_EVIDENCE = [
    {'evidenceId': 'delay_radar:abc', 'sourceModule': 'delay_radar', 'metricName': 'FLOAT_EROSION_totalFloat',
     'entityId': 'A1', 'scheduleVersionId': 'v2', 'metricValue': -5.0, 'unit': 'days', 'direction': 'DECREASED'},
]


def _claim(**overrides):
    base = {
        'claimType': 'metric_value', 'evidenceIds': ['delay_radar:abc'], 'entityId': 'A1',
        'metricName': 'FLOAT_EROSION_totalFloat', 'sourceVersionId': 'v2', 'value': -5.0, 'unit': 'days', 'direction': 'DECREASED',
    }
    base.update(overrides)
    return base


class ValidateAnalyticalClaimsTests(SimpleTestCase):
    def test_a_correct_claim_matching_evidence_exactly_is_valid(self):
        validated, rejected, outcome = validate_analytical_claims([_claim()], _RICH_EVIDENCE)
        self.assertEqual(len(validated), 1)
        self.assertEqual(rejected, [])
        self.assertEqual(outcome, 'ALL_VALID')

    def test_no_claims_is_its_own_distinct_outcome(self):
        validated, rejected, outcome = validate_analytical_claims([], _RICH_EVIDENCE)
        self.assertEqual(outcome, 'NO_CLAIMS')

    def test_fabricated_evidence_id_is_rejected(self):
        validated, rejected, outcome = validate_analytical_claims([_claim(evidenceIds=['made_up:999'])], _RICH_EVIDENCE)
        self.assertEqual(validated, [])
        self.assertIn('FABRICATED_EVIDENCE_ID', rejected[0]['rejectionReason'])
        self.assertEqual(outcome, 'ALL_REJECTED')

    def test_correct_evidence_id_but_wrong_numerical_value_is_rejected(self):
        # The exact scenario the directive calls out: a plausible but
        # WRONG number paired with a real evidenceId.
        validated, rejected, outcome = validate_analytical_claims([_claim(value=-30.0)], _RICH_EVIDENCE)
        self.assertEqual(validated, [])
        self.assertIn('VALUE_MISMATCH', rejected[0]['rejectionReason'])

    def test_wrong_unit_is_rejected(self):
        validated, rejected, outcome = validate_analytical_claims([_claim(unit='weeks')], _RICH_EVIDENCE)
        self.assertIn('UNIT_MISMATCH', rejected[0]['rejectionReason'])

    def test_reversed_direction_is_rejected(self):
        validated, rejected, outcome = validate_analytical_claims([_claim(direction='INCREASED')], _RICH_EVIDENCE)
        self.assertIn('DIRECTION_MISMATCH', rejected[0]['rejectionReason'])

    def test_wrong_entity_attribution_is_rejected(self):
        validated, rejected, outcome = validate_analytical_claims([_claim(entityId='A999')], _RICH_EVIDENCE)
        self.assertIn('ENTITY_MISMATCH', rejected[0]['rejectionReason'])

    def test_wrong_source_version_is_rejected(self):
        validated, rejected, outcome = validate_analytical_claims([_claim(sourceVersionId='v999')], _RICH_EVIDENCE)
        self.assertIn('VERSION_MISMATCH', rejected[0]['rejectionReason'])

    def test_causal_and_contractual_claim_types_are_categorically_rejected_even_with_perfect_evidence(self):
        for claim_type in ('causal', 'contractual'):
            validated, rejected, outcome = validate_analytical_claims([_claim(claimType=claim_type)], _RICH_EVIDENCE)
            self.assertEqual(validated, [], f'{claim_type} claim should never validate')
            self.assertIn('UNSUPPORTED_CLAIM_TYPE', rejected[0]['rejectionReason'])

    def test_mixed_valid_and_invalid_claims_produce_partially_valid_outcome(self):
        validated, rejected, outcome = validate_analytical_claims([_claim(), _claim(value=999.0)], _RICH_EVIDENCE)
        self.assertEqual(len(validated), 1)
        self.assertEqual(len(rejected), 1)
        self.assertEqual(outcome, 'PARTIALLY_VALID')

    def test_multiple_problems_on_one_claim_are_all_reported(self):
        validated, rejected, outcome = validate_analytical_claims([_claim(unit='weeks', direction='INCREASED')], _RICH_EVIDENCE)
        reason = rejected[0]['rejectionReason']
        self.assertIn('UNIT_MISMATCH', reason)
        self.assertIn('DIRECTION_MISMATCH', reason)


_COUNT_EVIDENCE = [{'evidenceId': 'delay_radar:count1', 'sourceModule': 'delay_radar', 'metricName': 'totalActiveWarnings',
                     'entityId': None, 'scheduleVersionId': None, 'metricValue': 697, 'unit': None, 'direction': None, 'valueType': 'count'}]
_DATE_EVIDENCE = [{'evidenceId': 'time_machine:date1', 'sourceModule': 'time_machine', 'metricName': 'milestoneForecastFinish',
                    'entityId': 'MS1', 'scheduleVersionId': 'v2', 'metricValue': '2026-03-10', 'unit': None, 'direction': None, 'valueType': 'date'}]
_PERCENTAGE_EVIDENCE = [{'evidenceId': 'time_machine:pct1', 'sourceModule': 'time_machine', 'metricName': 'startReliabilityPct',
                          'entityId': None, 'scheduleVersionId': None, 'metricValue': 50.8, 'unit': '%', 'direction': None, 'valueType': 'percentage'}]


class MetricSpecificToleranceTests(SimpleTestCase):
    def test_integer_count_requires_an_exact_match_not_a_close_one(self):
        claim = {'claimType': 'metric_value', 'evidenceIds': ['delay_radar:count1'], 'value': 698}
        validated, rejected, outcome = validate_analytical_claims([claim], _COUNT_EVIDENCE)
        self.assertIn('VALUE_MISMATCH', rejected[0]['rejectionReason'])

    def test_integer_count_exact_match_is_valid(self):
        claim = {'claimType': 'metric_value', 'evidenceIds': ['delay_radar:count1'], 'value': 697}
        validated, rejected, outcome = validate_analytical_claims([claim], _COUNT_EVIDENCE)
        self.assertEqual(len(validated), 1)

    def test_date_claim_is_compared_as_an_exact_string_never_numerically(self):
        wrong_date_claim = {'claimType': 'metric_value', 'evidenceIds': ['time_machine:date1'], 'value': '2026-03-11'}
        validated, rejected, outcome = validate_analytical_claims([wrong_date_claim], _DATE_EVIDENCE)
        self.assertIn('DATE_MISMATCH', rejected[0]['rejectionReason'])
        right_date_claim = {'claimType': 'metric_value', 'evidenceIds': ['time_machine:date1'], 'value': '2026-03-10'}
        validated2, rejected2, outcome2 = validate_analytical_claims([right_date_claim], _DATE_EVIDENCE)
        self.assertEqual(len(validated2), 1)

    def test_percentage_allows_a_small_rounding_margin_but_not_a_real_discrepancy(self):
        close_claim = {'claimType': 'metric_value', 'evidenceIds': ['time_machine:pct1'], 'value': 50.85}
        validated, rejected, outcome = validate_analytical_claims([close_claim], _PERCENTAGE_EVIDENCE)
        self.assertEqual(len(validated), 1)
        wrong_claim = {'claimType': 'metric_value', 'evidenceIds': ['time_machine:pct1'], 'value': 60.0}
        validated2, rejected2, outcome2 = validate_analytical_claims([wrong_claim], _PERCENTAGE_EVIDENCE)
        self.assertIn('VALUE_MISMATCH', rejected2[0]['rejectionReason'])
