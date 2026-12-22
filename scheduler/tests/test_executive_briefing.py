"""
Professional Executive Briefing and Weekly Schedule Narrative —
ScheduleIQ 2.0 Phase 5D items 6/7. Fed REAL evidence from
copilot_evidence.py's own builders (via real engine calls) — never a
hand-faked evidence list pretending to be real.
"""
from datetime import date

from django.test import SimpleTestCase

from scheduler.copilot_evidence import (
    build_cost_evm_evidence, build_critical_path_evidence, build_delay_radar_evidence,
    build_quality_gate_evidence, build_recovery_simulator_evidence, build_time_machine_evidence,
)
from scheduler.cost_engine import compute_cost_summary
from scheduler.delay_radar_engine import build_early_warnings
from scheduler.executive_briefing import build_executive_briefing, build_weekly_schedule_narrative
from scheduler.quality_engine import assess_quality
from .fixtures import make_activity


def _version(version_id, label, data_date, activities):
    return {'versionId': version_id, 'versionLabel': label, 'dataDate': data_date, 'activities': activities}


def _real_evidence():
    v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)])
    v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)])
    early_warnings = build_early_warnings('proj1', [v1, v2])
    quality_result = assess_quality(v2['activities'], date(2026, 1, 8))
    cost_summary = compute_cost_summary(v2['activities'], date(2026, 1, 8))

    evidence = []
    evidence.extend(build_delay_radar_evidence('proj1', early_warnings))
    evidence.extend(build_quality_gate_evidence('proj1', 'v2', date(2026, 1, 8), quality_result))
    evidence.extend(build_time_machine_evidence('proj1', {'available': False, 'reason': 'INSUFFICIENT_HISTORY'}, None))
    evidence.extend(build_critical_path_evidence('proj1', 'v2', '2026-01-08', v2['activities']))
    evidence.extend(build_cost_evm_evidence('proj1', 'v2', '2026-01-08', cost_summary))
    evidence.extend(build_recovery_simulator_evidence('proj1', []))
    return evidence


class BuildExecutiveBriefingTests(SimpleTestCase):
    def test_all_14_sections_are_present(self):
        evidence = _real_evidence()
        briefing = build_executive_briefing(evidence, {'id': 'proj1', 'name': 'Test Project'}, {'id': 'v2', 'dataDate': '2026-01-08'})
        sections = briefing['sections']
        expected = [
            'executiveSummary', 'projectAndDataDate', 'milestoneAndTurnoverStatus', 'baselineAndForecastMovement',
            'criticalityAndFloatConcerns', 'priorityRiskIndicators', 'procurementExposure', 'scheduleCommitmentReliability',
            'fourWeekLookahead', 'fieldAndManpowerFindings', 'costAndEvmFindings', 'existingRecoveryOptions',
            'recommendedManagementInvestigations', 'supportingEvidenceAndLimitations',
        ]
        for key in expected:
            self.assertIn(key, sections, f'missing section: {key}')

    def test_executive_summary_cites_real_numbers_from_evidence(self):
        evidence = _real_evidence()
        briefing = build_executive_briefing(evidence, {'id': 'proj1'}, {'id': 'v2'})
        self.assertIn('active Delay Radar warnings', briefing['sections']['executiveSummary']['text'])

    def test_unavailable_module_reports_explicit_reason_never_blank(self):
        evidence = _real_evidence()  # field_manpower/lookahead never included -> unavailable
        briefing = build_executive_briefing(evidence, {'id': 'proj1'}, {'id': 'v2'})
        lookahead_section = briefing['sections']['fourWeekLookahead']
        self.assertFalse(lookahead_section['available'])
        self.assertIsNotNone(lookahead_section['reason'])

    def test_recovery_options_explicitly_say_none_saved_never_fabricated(self):
        evidence = _real_evidence()
        briefing = build_executive_briefing(evidence, {'id': 'proj1'}, {'id': 'v2'})
        recovery_section = briefing['sections']['existingRecoveryOptions']
        self.assertFalse(recovery_section['available'])
        self.assertIn('No saved recovery scenarios', recovery_section['reason'])

    def test_supporting_evidence_section_lists_every_evidence_id(self):
        evidence = _real_evidence()
        briefing = build_executive_briefing(evidence, {'id': 'proj1'}, {'id': 'v2'})
        self.assertEqual(briefing['sections']['supportingEvidenceAndLimitations']['evidenceCount'], len(evidence))

    def test_recommended_investigations_reflect_real_critical_count(self):
        evidence = _real_evidence()
        briefing = build_executive_briefing(evidence, {'id': 'proj1'}, {'id': 'v2'})
        investigations = briefing['sections']['recommendedManagementInvestigations']['findings']
        self.assertTrue(any('Total-Float-critical' in i for i in investigations))


class TruncationHonestyTests(SimpleTestCase):
    def test_a_category_absent_only_due_to_truncation_discloses_that_rather_than_claiming_zero(self):
        # 30 activities so FLOAT_EROSION warnings alone fill the bounded
        # top-8, forcing CONSTRAINT_RISK out entirely even though real
        # constraint changes exist in the full register -- the exact
        # real-data pattern this fix addresses.
        v1 = _version('v1', 'U1', '2026-01-01', [
            make_activity(f'A{i}', dur=5.0, total_float=10.0, constraintType='CS_MSOA' if i == 0 else None) for i in range(30)
        ])
        v2 = _version('v2', 'U2', '2026-01-08', [
            make_activity(f'A{i}', dur=5.0, total_float=-5.0, constraintType='CS_MEO' if i == 0 else None) for i in range(30)
        ])
        early_warnings = build_early_warnings('proj1', [v1, v2])
        categories = {w['category'] for w in early_warnings['warnings']}
        self.assertIn('CONSTRAINT_RISK', categories)  # a real constraint change genuinely exists

        evidence = build_delay_radar_evidence('proj1', early_warnings, limit=8)
        present_categories = {(i.get('navigationContext') or {}).get('category') for i in evidence}
        self.assertNotIn('CONSTRAINT_RISK', present_categories)  # but was truncated out of the bounded top-8

        briefing = build_executive_briefing(evidence, {'id': 'proj1'}, {'id': 'v2'})
        narrative = build_weekly_schedule_narrative(evidence, {'id': 'proj1'}, {'id': 'v2'})
        for section in (briefing['sections']['priorityRiskIndicators'], narrative['sections']['observedLogicAndConstraintChanges']):
            if not section['available']:
                self.assertIn('does NOT confirm zero', section['reason'])


class BuildWeeklyScheduleNarrativeTests(SimpleTestCase):
    def test_is_a_genuinely_different_shape_from_the_executive_briefing(self):
        evidence = _real_evidence()
        narrative = build_weekly_schedule_narrative(evidence, {'id': 'proj1'}, {'id': 'v2'})
        self.assertEqual(narrative['reportType'], 'WEEKLY_SCHEDULE_NARRATIVE')
        self.assertIn('observedLogicAndConstraintChanges', narrative['sections'])
        self.assertIn('outstandingInformationRequired', narrative['sections'])
        self.assertNotIn('executiveSummary', narrative['sections'])

    def test_never_asserts_a_delay_cause_only_observed_facts(self):
        import re
        evidence = _real_evidence()
        narrative = build_weekly_schedule_narrative(evidence, {'id': 'proj1'}, {'id': 'v2'})
        all_text = str(narrative['sections']).lower()
        for forbidden in ('caused by', 'responsible for', 'entitlement'):
            self.assertNotIn(forbidden, all_text)
        # Whole-word match only -- "unreliable"/"reliability" legitimately
        # contain "liable" as a mere substring and are not liability claims.
        self.assertIsNone(re.search(r'\bliable\b', all_text))

    def test_missing_longest_path_coverage_is_flagged_as_outstanding_information(self):
        evidence = _real_evidence()  # no onLongestPathVerified flags set
        narrative = build_weekly_schedule_narrative(evidence, {'id': 'proj1'}, {'id': 'v2'})
        # The narrative builder's own check looks at critical_path's
        # project-level verifiedLongestPathActivityCount item -- confirm
        # that item is itself genuinely unavailable in this fixture first.
        critical_path_items = [e for e in evidence if e['sourceModule'] == 'critical_path']
        lp_item = next(i for i in critical_path_items if i['metricName'] == 'verifiedLongestPathActivityCount')
        self.assertEqual(lp_item['confidence'], 'UNAVAILABLE')
        outstanding = narrative['sections']['outstandingInformationRequired']['findings']
        self.assertTrue(any('Longest Path' in o for o in outstanding))
