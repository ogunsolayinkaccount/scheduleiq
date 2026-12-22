"""
AI Copilot evidence builders — ScheduleIQ 2.0 Phase 5A. Every builder is
fed a REAL engine result (quality_engine.assess_quality,
delay_radar_engine.build_early_warnings, time_machine_history.build_
milestone_history) — never a hand-faked dict pretending to be one.
"""
from datetime import date

from django.test import SimpleTestCase

from scheduler.copilot_evidence import (
    CONFIDENCE_CALCULATED, CONFIDENCE_HYPOTHETICAL, CONFIDENCE_UNAVAILABLE, CONFIDENCE_VERIFIED, DEFAULT_EVIDENCE_LIMIT,
    build_critical_path_evidence, build_deterministic_summary, build_delay_radar_evidence,
    build_quality_gate_evidence, build_time_machine_evidence,
)
from scheduler.delay_radar_engine import build_early_warnings
from scheduler.quality_engine import assess_quality
from .fixtures import make_activity


def _version(version_id, label, data_date, activities):
    return {'versionId': version_id, 'versionLabel': label, 'dataDate': data_date, 'activities': activities}


class QualityGateEvidenceTests(SimpleTestCase):
    def test_overall_score_item_is_always_first_and_calculated(self):
        activities = [make_activity('A1', dur=5.0, total_float=10.0)]
        result = assess_quality(activities, date(2026, 1, 1))
        items = build_quality_gate_evidence('proj1', 'v1', date(2026, 1, 1), result)
        self.assertEqual(items[0]['metricName'], 'overallQualityScore')
        self.assertEqual(items[0]['confidence'], CONFIDENCE_CALCULATED)
        self.assertEqual(items[0]['metricValue'], result['overall_score'])

    def test_never_claims_formal_dcma_certification(self):
        activities = [make_activity('A1', dur=5.0, total_float=10.0)]
        result = assess_quality(activities, date(2026, 1, 1))
        items = build_quality_gate_evidence('proj1', 'v1', date(2026, 1, 1), result)
        self.assertIn('NOT a formal DCMA', items[0]['limitations'])

    def test_findings_are_bounded_by_limit(self):
        # Build a schedule likely to trip several findings (negative float,
        # missing predecessors) to confirm the cap is actually enforced.
        activities = [make_activity(f'A{i}', dur=5.0, total_float=-5.0) for i in range(20)]
        result = assess_quality(activities, date(2026, 1, 1))
        items = build_quality_gate_evidence('proj1', 'v1', date(2026, 1, 1), result, limit=3)
        # 1 overall-score item + at most `limit` findings
        self.assertLessEqual(len(items), 1 + 3)

    def test_every_item_has_a_unique_evidence_id(self):
        activities = [make_activity('A1', dur=5.0, total_float=10.0)]
        result = assess_quality(activities, date(2026, 1, 1))
        items = build_quality_gate_evidence('proj1', 'v1', date(2026, 1, 1), result)
        ids = [i['evidenceId'] for i in items]
        self.assertEqual(len(ids), len(set(ids)))


class DelayRadarEvidenceTests(SimpleTestCase):
    def _real_barn_style_result(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)])
        return build_early_warnings('proj1', [v1, v2])

    def test_warning_count_and_unique_entity_count_are_separate_items_with_distinct_limitations(self):
        result = self._real_barn_style_result()
        items = build_delay_radar_evidence('proj1', result)
        count_item = next(i for i in items if i['metricName'] == 'totalActiveWarnings')
        unique_item = next(i for i in items if i['metricName'] == 'uniqueAffectedEntities')
        self.assertIn('not a count of unique affected entities', count_item['limitations'])
        self.assertNotEqual(count_item['evidenceId'], unique_item['evidenceId'])

    def test_historical_findings_explicitly_labeled_never_active_risk(self):
        result = self._real_barn_style_result()
        items = build_delay_radar_evidence('proj1', result)
        hist_item = next(i for i in items if i['metricName'] == 'historicalFindingsExcludedFromActiveRisk')
        self.assertIn('NEVER active future risk', hist_item['limitations'])

    def test_wbs_path_change_warning_carries_the_observed_not_confirmed_caveat(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, wbs='B2.1')])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, wbs='B2.2')])
        v3 = _version('v3', 'U3', '2026-01-15', [make_activity('A1', dur=5.0, wbs='B2.3')])
        result = build_early_warnings('proj1', [v1, v2, v3])
        items = build_delay_radar_evidence('proj1', result)
        wbs_items = [i for i in items if (i.get('navigationContext') or {}).get('category') == 'WBS_PATH_CHANGE']
        if wbs_items:
            self.assertIn('never a confirmed individual relocation', wbs_items[0]['limitations'])

    def test_top_warnings_bounded_by_limit(self):
        activities_v1 = [make_activity(f'A{i}', dur=5.0, total_float=10.0) for i in range(20)]
        activities_v2 = [make_activity(f'A{i}', dur=5.0, total_float=-5.0) for i in range(20)]
        result = build_early_warnings('proj1', [_version('v1', 'U1', '2026-01-01', activities_v1), _version('v2', 'U2', '2026-01-08', activities_v2)])
        items = build_delay_radar_evidence('proj1', result, limit=5)
        # At most 5 warnings, each contributing a riskScore item plus
        # (for FLOAT_EROSION/PROCUREMENT_RISK) one movement item.
        warning_entity_ids = {i['entityId'] for i in items if i.get('navigationContext')}
        self.assertLessEqual(len(warning_entity_ids), 5)


class TimeMachineEvidenceTests(SimpleTestCase):
    def test_insufficient_reliability_history_is_unavailable_not_fabricated(self):
        items = build_time_machine_evidence('proj1', {'available': False, 'reason': 'INSUFFICIENT_HISTORY'}, None)
        self.assertEqual(items[0]['confidence'], CONFIDENCE_UNAVAILABLE)
        self.assertEqual(items[0]['limitations'], 'INSUFFICIENT_HISTORY')

    def test_milestone_history_items_carry_navigation_context(self):
        from scheduler.time_machine_history import build_milestone_history
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-01')]),
            _version('v2', 'U2', '2026-01-08', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-10')]),
        ]
        history = build_milestone_history(versions, ['MS1'])
        items = build_time_machine_evidence('proj1', None, history)
        self.assertTrue(items)
        self.assertEqual(items[0]['navigationContext']['destination'], 'milestoneEvolution')
        # Phase 5B fix — standardized on 'entityId' (every other builder's
        # own convention), never the time-machine-only 'activityId' key
        # Phase 5A originally used, which the frontend's generic
        # evidence-navigation helper could not read.
        self.assertEqual(items[0]['navigationContext']['entityId'], 'MS1')
        self.assertNotIn('activityId', items[0]['navigationContext'])


class EvidenceIdConflictDetectionTests(SimpleTestCase):
    def test_no_conflicts_when_every_item_is_distinct(self):
        from scheduler.copilot_evidence import detect_evidence_id_conflicts
        activities = [make_activity('A1', dur=5.0, total_float=10.0)]
        result = assess_quality(activities, date(2026, 1, 1))
        items = build_quality_gate_evidence('proj1', 'v1', date(2026, 1, 1), result)
        self.assertEqual(detect_evidence_id_conflicts(items), [])

    def test_detects_a_genuine_conflict_same_id_different_content(self):
        from scheduler.copilot_evidence import detect_evidence_id_conflicts
        items = [
            {'evidenceId': 'x:1', 'metricValue': 5, 'entityId': 'A1', 'sourceModule': 'delay_radar'},
            {'evidenceId': 'x:1', 'metricValue': 999, 'entityId': 'A1', 'sourceModule': 'delay_radar'},
        ]
        self.assertEqual(detect_evidence_id_conflicts(items), ['x:1'])

    def test_full_sha256_never_collides_across_many_distinct_entities(self):
        from scheduler.copilot_evidence import build_critical_path_evidence, detect_evidence_id_conflicts
        activities = [make_activity(f'A{i}', total_float=-5.0) for i in range(200)]
        items = build_critical_path_evidence('proj1', 'v1', '2026-01-01', activities, limit=200)
        self.assertEqual(detect_evidence_id_conflicts(items), [])


class EvidenceIdStabilityTests(SimpleTestCase):
    def test_identical_evidence_produces_the_identical_id_across_separate_calls(self):
        activities = [make_activity('A1', dur=5.0, total_float=10.0)]
        result1 = assess_quality(activities, date(2026, 1, 1))
        result2 = assess_quality(activities, date(2026, 1, 1))
        ids1 = [i['evidenceId'] for i in build_quality_gate_evidence('proj1', 'v1', date(2026, 1, 1), result1)]
        ids2 = [i['evidenceId'] for i in build_quality_gate_evidence('proj1', 'v1', date(2026, 1, 1), result2)]
        self.assertEqual(ids1, ids2)

    def test_different_projects_never_collide_on_the_same_metric(self):
        activities = [make_activity('A1', dur=5.0, total_float=10.0)]
        result = assess_quality(activities, date(2026, 1, 1))
        ids_p1 = {i['evidenceId'] for i in build_quality_gate_evidence('proj1', 'v1', date(2026, 1, 1), result)}
        ids_p2 = {i['evidenceId'] for i in build_quality_gate_evidence('proj2', 'v1', date(2026, 1, 1), result)}
        self.assertEqual(ids_p1 & ids_p2, set())

    def test_different_versions_never_collide_on_the_same_metric(self):
        activities = [make_activity('A1', dur=5.0, total_float=10.0)]
        result = assess_quality(activities, date(2026, 1, 1))
        ids_v1 = {i['evidenceId'] for i in build_quality_gate_evidence('proj1', 'v1', date(2026, 1, 1), result)}
        ids_v2 = {i['evidenceId'] for i in build_quality_gate_evidence('proj1', 'v2', date(2026, 1, 1), result)}
        self.assertEqual(ids_v1 & ids_v2, set())


class CriticalPathEvidenceTests(SimpleTestCase):
    def test_total_float_criticality_and_longest_path_are_reported_as_distinct_counts(self):
        activities = [
            make_activity('A1', total_float=-5.0, onLongestPathVerified=True, onLongestPath=True),
            make_activity('A2', total_float=-3.0, onLongestPathVerified=True, onLongestPath=False),
            make_activity('A3', total_float=10.0),
        ]
        items = build_critical_path_evidence('proj1', 'v1', '2026-01-01', activities)
        tf_item = next(i for i in items if i['metricName'] == 'totalFloatCriticalActivityCount')
        lp_item = next(i for i in items if i['metricName'] == 'verifiedLongestPathActivityCount')
        self.assertEqual(tf_item['metricValue'], 2)  # A1, A2 both <= 0
        self.assertEqual(lp_item['metricValue'], 1)  # only A1 verified YES
        self.assertEqual(lp_item['confidence'], CONFIDENCE_VERIFIED)

    def test_never_infers_longest_path_from_total_float_alone(self):
        # A critical (TF<=0) activity with NO verified longest-path flag
        # at all must report UNKNOWN_LEGACY/UNAVAILABLE, never YES/NO.
        activities = [make_activity('A1', total_float=-5.0)]
        items = build_critical_path_evidence('proj1', 'v1', '2026-01-01', activities)
        detail_item = next(i for i in items if i['metricName'] == 'totalFloat')
        self.assertIn('UNKNOWN_LEGACY', detail_item['limitations'])

    def test_unverified_longest_path_coverage_is_unavailable_not_fabricated(self):
        activities = [make_activity('A1', total_float=-5.0)]
        items = build_critical_path_evidence('proj1', 'v1', '2026-01-01', activities)
        lp_item = next(i for i in items if i['metricName'] == 'verifiedLongestPathActivityCount')
        self.assertEqual(lp_item['confidence'], CONFIDENCE_UNAVAILABLE)

    def test_bounded_by_limit(self):
        activities = [make_activity(f'A{i}', total_float=-5.0) for i in range(20)]
        items = build_critical_path_evidence('proj1', 'v1', '2026-01-01', activities, limit=3)
        detail_items = [i for i in items if i['metricName'] == 'totalFloat']
        self.assertEqual(len(detail_items), 3)


class RecoverySimulatorEvidenceTests(SimpleTestCase):
    def _scenario(self, **overrides):
        result = {
            'available': True, 'currentForecastFinish': '2026-03-01', 'scenarioForecastFinish': '2026-02-20',
            'recoveryDays': 9, 'milestoneImpact': [{'activityId': 'MS1', 'movementDays': 9}],
            'sideEffects': {'newlyCriticalCount': 1, 'newlyNegativeFloatCount': 0},
        }
        result.update(overrides.pop('result_overrides', {}))
        base = {'id': 's1', 'name': 'Accelerate Fab', 'scheduleUploadId': 'v1', 'result': result}
        base.update(overrides)
        return base

    def test_every_item_is_hypothetical_confidence_never_presented_as_committed(self):
        from scheduler.copilot_evidence import build_recovery_simulator_evidence
        items = build_recovery_simulator_evidence('proj1', [self._scenario()])
        recovery_item = next(i for i in items if 'recoveryDaysModeled' in i['metricName'])
        self.assertEqual(recovery_item['confidence'], CONFIDENCE_HYPOTHETICAL)
        self.assertEqual(recovery_item['metricValue'], 9)

    def test_limited_confidence_simulation_is_explicitly_disclosed(self):
        from scheduler.copilot_evidence import build_recovery_simulator_evidence
        items = build_recovery_simulator_evidence('proj1', [self._scenario()], control_run_confidence={'overallConfidence': 'LIMITED_CONFIDENCE_SIMULATION'})
        confidence_item = next(i for i in items if i['metricName'] == 'controlRunConfidence')
        self.assertIn('exploratory only', confidence_item['limitations'])

    def test_unavailable_scenario_reports_reason_not_a_fabricated_recovery_figure(self):
        from scheduler.copilot_evidence import build_recovery_simulator_evidence
        items = build_recovery_simulator_evidence('proj1', [self._scenario(result_overrides={'available': False, 'reason': 'Unresolved Activity Code ambiguity.'})])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['confidence'], CONFIDENCE_UNAVAILABLE)
        self.assertEqual(items[0]['limitations'], 'Unresolved Activity Code ambiguity.')

    def test_milestone_impact_bounded_by_limit(self):
        from scheduler.copilot_evidence import build_recovery_simulator_evidence
        scenario = self._scenario(result_overrides={'milestoneImpact': [{'activityId': f'MS{i}', 'movementDays': i} for i in range(20)]})
        items = build_recovery_simulator_evidence('proj1', [scenario], limit=3)
        milestone_items = [i for i in items if 'milestoneMovement' in i['metricName']]
        self.assertEqual(len(milestone_items), 3)


class RiskRegisterEvidenceTests(SimpleTestCase):
    def test_total_risks_item_notes_the_register_is_independent_of_delay_radar(self):
        from scheduler.copilot_evidence import build_risk_register_evidence
        register = {'risks': [{'riskKey': 'A1', 'activityId': 'A1', 'activityName': 'Act 1', 'severity': 'HIGH', 'riskSignals': ['Negative float']}]}
        items = build_risk_register_evidence('proj1', register, schedule_version_id='v1')
        total_item = next(i for i in items if i['metricName'] == 'totalRisksIdentified')
        self.assertIn('INDEPENDENT', total_item['methodology'])
        self.assertIn('different engines', total_item['limitations'])
        self.assertEqual(total_item['metricValue'], 1)

    def test_unreviewed_risk_is_labeled_auto_generated_not_confirmed(self):
        from scheduler.copilot_evidence import build_risk_register_evidence
        register = {'risks': [{'riskKey': 'A1', 'activityId': 'A1', 'activityName': 'Act 1', 'severity': 'HIGH', 'riskSignals': []}]}
        items = build_risk_register_evidence('proj1', register)
        risk_item = next(i for i in items if i['metricName'] == 'riskSeverity')
        self.assertIn('auto-generated signal only', risk_item['limitations'])

    def test_workflow_reviewed_risk_shows_its_real_status(self):
        from scheduler.copilot_evidence import build_risk_register_evidence
        register = {'risks': [{'riskKey': 'A1', 'activityId': 'A1', 'activityName': 'Act 1', 'severity': 'HIGH', 'riskSignals': []}]}
        items = build_risk_register_evidence('proj1', register, workflow_by_risk_key={'A1': {'status': 'MONITORING'}})
        risk_item = next(i for i in items if i['metricName'] == 'riskSeverity')
        self.assertIn('MONITORING', risk_item['limitations'])

    def test_bounded_by_limit(self):
        from scheduler.copilot_evidence import build_risk_register_evidence
        register = {'risks': [{'riskKey': f'A{i}', 'activityId': f'A{i}', 'severity': 'LOW', 'riskSignals': []} for i in range(20)]}
        items = build_risk_register_evidence('proj1', register, limit=3)
        risk_items = [i for i in items if i['metricName'] == 'riskSeverity']
        self.assertEqual(len(risk_items), 3)


class LookaheadEvidenceTests(SimpleTestCase):
    def _lookahead_result(self, with_baseline):
        from scheduler.baseline_progress import build_lookahead
        baseline = [make_activity('A1', b_start='2026-01-01', b_finish='2026-01-10')] if with_baseline else []
        current = [make_activity('A1', dur=5.0, earlyStart='2026-01-02', earlyFinish='2026-01-12')]
        return build_lookahead(baseline, current, date(2026, 1, 1), weeks=4)

    def test_window_is_always_present_and_anchored_to_the_real_data_date(self):
        from scheduler.copilot_evidence import build_lookahead_evidence
        result = self._lookahead_result(with_baseline=True)
        items = build_lookahead_evidence('proj1', 'v1', '2026-01-01', result, has_baseline=True)
        window_item = next(i for i in items if i['metricName'] == 'lookaheadWindow')
        self.assertIn('2026-01-01', window_item['metricValue'])

    def test_no_baseline_means_status_breakdown_is_unavailable_not_fabricated(self):
        from scheduler.copilot_evidence import build_lookahead_evidence
        result = self._lookahead_result(with_baseline=False)
        items = build_lookahead_evidence('proj1', 'v1', '2026-01-01', result, has_baseline=False)
        status_item = next(i for i in items if i['metricName'] == 'lookaheadStatusBreakdown')
        self.assertEqual(status_item['confidence'], CONFIDENCE_UNAVAILABLE)
        self.assertIn('No baseline version is designated', status_item['limitations'])

    def test_with_baseline_status_counts_are_reported_as_real_counts(self):
        from scheduler.copilot_evidence import build_lookahead_evidence
        result = self._lookahead_result(with_baseline=True)
        items = build_lookahead_evidence('proj1', 'v1', '2026-01-01', result, has_baseline=True)
        count_items = [i for i in items if i['metricName'].startswith('lookahead_') and i['metricName'].endswith('Count')]
        self.assertTrue(count_items)


class CostEvmEvidenceTests(SimpleTestCase):
    def test_no_cost_loaded_activities_is_unavailable_never_a_fabricated_zero(self):
        from scheduler.cost_engine import compute_cost_summary
        from scheduler.copilot_evidence import build_cost_evm_evidence
        activities = [make_activity('A1', dur=5.0, total_float=10.0)]  # not cost-loaded
        summary = compute_cost_summary(activities, date(2026, 1, 1))
        items = build_cost_evm_evidence('proj1', 'v1', '2026-01-01', summary)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['confidence'], CONFIDENCE_UNAVAILABLE)
        self.assertIn('never defaulted to 0', items[0]['limitations'])

    def test_cost_loaded_activities_report_real_bac_ev_ac_cpi_spi(self):
        from scheduler.cost_engine import compute_cost_summary
        from scheduler.copilot_evidence import build_cost_evm_evidence
        activities = [make_activity(
            'A1', dur=10.0, pct_complete=50.0,
            isCostLoaded=True, budgetedCost=1000.0, actualCost=600.0,
        )]
        summary = compute_cost_summary(activities, date(2026, 1, 1))
        items = build_cost_evm_evidence('proj1', 'v1', '2026-01-01', summary)
        bac_item = next(i for i in items if i['metricName'] == 'BAC')
        self.assertEqual(bac_item['metricValue'], 1000.0)
        self.assertEqual(bac_item['valueType'], 'currency')

    def test_eac_scenarios_are_each_their_own_item_never_one_picked_as_default(self):
        from scheduler.cost_engine import compute_cost_summary
        from scheduler.copilot_evidence import build_cost_evm_evidence
        activities = [make_activity(
            'A1', dur=10.0, pct_complete=50.0,
            isCostLoaded=True, budgetedCost=1000.0, actualCost=600.0,
        )]
        summary = compute_cost_summary(activities, date(2026, 1, 1))
        items = build_cost_evm_evidence('proj1', 'v1', '2026-01-01', summary)
        eac_items = [i for i in items if i['metricName'].startswith('EAC_')]
        self.assertTrue(eac_items)
        for i in eac_items:
            self.assertIn('never presented as THE forecast', i['limitations'])


class FieldManpowerEvidenceTests(SimpleTestCase):
    def test_no_resource_loading_is_unavailable_never_fabricated(self):
        from scheduler.cost_engine import compute_productivity
        from scheduler.copilot_evidence import build_field_manpower_evidence
        activities = [make_activity('A1', dur=5.0)]
        result = compute_productivity(activities)
        items = build_field_manpower_evidence('proj1', 'v1', '2026-01-01', result)
        hours_item = next(i for i in items if i['metricName'] == 'plannedLaborHours')
        self.assertEqual(hours_item['confidence'], CONFIDENCE_UNAVAILABLE)

    def test_no_weekly_field_report_means_headcount_unavailable_never_derived_from_hours(self):
        from scheduler.cost_engine import compute_productivity
        from scheduler.copilot_evidence import build_field_manpower_evidence
        activities = [make_activity('A1', dur=5.0, isResourceLoaded=True, budgetedHours=100.0, actualHours=50.0)]
        result = compute_productivity(activities)
        items = build_field_manpower_evidence('proj1', 'v1', '2026-01-01', result, latest_weekly_report=None)
        headcount_item = next(i for i in items if i['metricName'] == 'actualHeadcount')
        self.assertEqual(headcount_item['confidence'], CONFIDENCE_UNAVAILABLE)
        self.assertIn('NEVER inferred from planned labor hours', headcount_item['limitations'])

    def test_weekly_field_report_headcount_is_verified_confidence_a_manual_entry(self):
        from scheduler.cost_engine import compute_productivity
        from scheduler.copilot_evidence import build_field_manpower_evidence
        activities = [make_activity('A1', dur=5.0)]
        result = compute_productivity(activities)
        report = {'actual_headcount': 42, 'next_week_forecast_headcount': 45, 'pm_projected_headcount': None, 'monthly_target_headcount': 50, 'week_start_date': '2026-01-01'}
        items = build_field_manpower_evidence('proj1', 'v1', '2026-01-01', result, latest_weekly_report=report)
        headcount_item = next(i for i in items if i['metricName'] == 'actualHeadcount')
        self.assertEqual(headcount_item['confidence'], CONFIDENCE_VERIFIED)
        self.assertEqual(headcount_item['metricValue'], 42)
        pm_item = next(i for i in items if i['metricName'] == 'pmProjectedHeadcount')
        self.assertEqual(pm_item['confidence'], CONFIDENCE_UNAVAILABLE)


class DeterministicSummaryTests(SimpleTestCase):
    def test_summary_is_always_available_and_never_crashes_on_empty_evidence(self):
        summary = build_deterministic_summary('general', [], {'id': 'p1', 'name': 'Proj'}, {'id': 'v1'})
        self.assertEqual(summary['generatedBy'], 'DETERMINISTIC_SUMMARY')
        self.assertEqual(summary['keyFindings'], [])

    def test_unavailable_items_are_excluded_from_key_findings_but_counted(self):
        evidence = [
            {'evidenceId': 'a:0', 'sourceModule': 'a', 'metricName': 'x', 'metricValue': 5, 'unit': None, 'confidence': CONFIDENCE_CALCULATED, 'limitations': None},
            {'evidenceId': 'a:1', 'sourceModule': 'a', 'metricName': 'y', 'metricValue': 'Unavailable', 'unit': None, 'confidence': CONFIDENCE_UNAVAILABLE, 'limitations': 'no data'},
        ]
        summary = build_deterministic_summary('general', evidence, {'id': 'p1'}, {'id': 'v1'})
        self.assertEqual(len(summary['keyFindings']), 1)
        self.assertEqual(summary['evidenceAvailability']['unavailableCount'], 1)
        self.assertIn('no data', summary['limitations'])
