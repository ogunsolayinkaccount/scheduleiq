"""
Predictive Delay Radar — Early Warning Engine tests (ScheduleIQ 2.0
Phase 4, first increment). Deterministic, synthetic multi-version
fixtures — proving exactly what delay_radar_engine.py's orchestration
does and does NOT claim, before it is trusted as the foundation of the
Predictive Delay Radar dashboard.
"""
from datetime import date

from django.test import SimpleTestCase

from scheduler.delay_radar_engine import (
    build_early_warnings, build_float_erosion_trend, build_historical_risk_trend, build_logic_and_constraint_risk,
    build_procurement_risk, classify_procurement_activities, compute_schedule_reliability_trend,
    detect_milestone_deterioration, derive_imported_milestone_ids, _collapse_same_day_versions,
    CONFIDENCE_INFERRED, CONFIDENCE_VERIFIED, MILESTONE_SOURCE_IMPORTED, MILESTONE_SOURCE_USER_DESIGNATED,
)
from .fixtures import make_activity


def _version(version_id, label, data_date, activities):
    return {'versionId': version_id, 'versionLabel': label, 'dataDate': data_date, 'activities': activities}


class MilestoneDeteriorationTests(SimpleTestCase):
    def _history_for(self, finishes):
        from scheduler.time_machine_history import build_milestone_history
        versions = [
            _version(f'v{i}', f'Update {i}', f'2026-01-{i:02d}', [make_activity('MS1', dur=0.0, is_milestone=True, finish=f, earlyFinish=f)])
            for i, f in enumerate(finishes, start=1)
        ]
        return build_milestone_history(versions, ['MS1'])

    def test_three_consecutive_deteriorations_produce_a_warning(self):
        history = self._history_for(['2026-03-01', '2026-03-05', '2026-03-12', '2026-03-20'])
        warnings = detect_milestone_deterioration(history, 'proj1')
        self.assertEqual(len(warnings), 1)
        w = warnings[0]
        self.assertEqual(w['category'], 'MILESTONE_FORECAST_DETERIORATION')
        self.assertEqual(w['entityId'], 'MS1')
        self.assertEqual(w['historicalComparison']['consecutiveDeterioratingUpdates'], 3)
        self.assertGreater(w['riskScore'], 0)

    def test_only_two_consecutive_deteriorations_is_not_enough(self):
        history = self._history_for(['2026-03-01', '2026-03-01', '2026-03-05', '2026-03-12'])
        warnings = detect_milestone_deterioration(history, 'proj1')
        self.assertEqual(warnings, [])

    def test_a_streak_broken_by_a_recent_improvement_is_not_flagged(self):
        # Deteriorated 3 times, then recovered on the LATEST update — a
        # streak that is not persistent NOW must not warn.
        history = self._history_for(['2026-03-01', '2026-03-05', '2026-03-12', '2026-03-20', '2026-03-15'])
        warnings = detect_milestone_deterioration(history, 'proj1')
        self.assertEqual(warnings, [])

    def test_warning_id_is_deterministic(self):
        history = self._history_for(['2026-03-01', '2026-03-05', '2026-03-12', '2026-03-20'])
        w1 = detect_milestone_deterioration(history, 'proj1')
        w2 = detect_milestone_deterioration(history, 'proj1')
        self.assertEqual(w1[0]['warningId'], w2[0]['warningId'])

    def test_contractual_milestone_is_labeled_and_scores_higher(self):
        history = self._history_for(['2026-03-01', '2026-03-05', '2026-03-12', '2026-03-20'])
        plain = detect_milestone_deterioration(history, 'proj1')
        contractual = detect_milestone_deterioration(history, 'proj1', contractual_ids={'MS1'})
        self.assertFalse(plain[0]['isContractual'])
        self.assertTrue(contractual[0]['isContractual'])
        self.assertGreater(contractual[0]['riskScore'], plain[0]['riskScore'])

    def test_milestone_source_defaults_to_imported_and_can_be_overridden(self):
        history = self._history_for(['2026-03-01', '2026-03-05', '2026-03-12', '2026-03-20'])
        default_source = detect_milestone_deterioration(history, 'proj1')
        self.assertEqual(default_source[0]['milestoneSource'], MILESTONE_SOURCE_IMPORTED)
        designated = detect_milestone_deterioration(history, 'proj1', milestone_source_by_id={'MS1': MILESTONE_SOURCE_USER_DESIGNATED})
        self.assertEqual(designated[0]['milestoneSource'], MILESTONE_SOURCE_USER_DESIGNATED)


class DeriveImportedMilestoneIdsTests(SimpleTestCase):
    def test_isMilestone_activities_are_derived_without_any_milestone_definition(self):
        acts = [
            make_activity('MS1', dur=0.0, is_milestone=True),
            make_activity('A1', dur=5.0, is_milestone=False),
        ]
        self.assertEqual(derive_imported_milestone_ids(acts), ['MS1'])

    def test_no_milestones_in_source_yields_an_empty_list_not_a_crash(self):
        acts = [make_activity('A1', dur=5.0)]
        self.assertEqual(derive_imported_milestone_ids(acts), [])


class CollapseSameDayVersionsTests(SimpleTestCase):
    def test_distinct_data_dates_are_never_collapsed(self):
        v1 = _version('v1', 'U1', '2026-01-01', [])
        v2 = _version('v2', 'U2', '2026-01-08', [])
        collapsed, periods = _collapse_same_day_versions([v1, v2])
        self.assertEqual(len(collapsed), 2)
        self.assertEqual(len(periods), 2)
        self.assertFalse(periods[0]['isSameDayRevision'])

    def test_same_day_revision_collapses_to_the_latest_upload(self):
        v1 = _version('v1', 'U1', '2026-01-01', [])
        v2a = _version('v2a', 'Same Day A', '2026-01-08', [make_activity('A1', total_float=5.0)])
        v2b = _version('v2b', 'Same Day B', '2026-01-08', [make_activity('A1', total_float=3.0)])
        collapsed, periods = _collapse_same_day_versions([v1, v2a, v2b])
        self.assertEqual(len(collapsed), 2)  # v2a/v2b collapsed to ONE observation point
        self.assertEqual(collapsed[-1]['versionId'], 'v2b')  # latest upload wins
        self.assertTrue(periods[-1]['isSameDayRevision'])
        self.assertEqual(periods[-1]['versionIds'], ['v2a', 'v2b'])

    def test_no_raw_version_is_ever_deleted_from_the_mapping(self):
        v1 = _version('v1', 'U1', '2026-01-01', [])
        v2a = _version('v2a', 'A', '2026-01-08', [])
        v2b = _version('v2b', 'B', '2026-01-08', [])
        v3 = _version('v3', 'U3', '2026-01-15', [])
        _, periods = _collapse_same_day_versions([v1, v2a, v2b, v3])
        all_ids = {vid for p in periods for vid in p['versionIds']}
        self.assertEqual(all_ids, {'v1', 'v2a', 'v2b', 'v3'})


class FloatErosionTests(SimpleTestCase):
    def test_fewer_than_two_versions_is_unavailable_not_fabricated(self):
        result = build_float_erosion_trend([_version('v1', 'Update 1', '2026-01-01', [])], 'proj1')
        self.assertFalse(result['available'])

    def test_newly_negative_float_is_flagged(self):
        v1 = _version('v1', 'Update 1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'Update 2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)])
        result = build_float_erosion_trend([v1, v2], 'proj1')
        self.assertTrue(result['available'])
        self.assertEqual(len(result['warnings']), 1)
        w = result['warnings'][0]
        self.assertEqual(w['category'], 'FLOAT_EROSION')
        # A strictly-positive-to-strictly-negative crossing is scored as
        # "newly critical" (see the double-count fix test below) — the
        # observational summary metric below still counts the real fact
        # that float became negative, regardless of which driver scored it.
        self.assertIn('now critical', ' '.join(w['evidence']))
        self.assertEqual(result['summary']['newlyNegativeFloatCount'], 1)
        self.assertEqual(w['exposureType'], 'ACTIVE_FUTURE_RISK')

    def test_positive_to_negative_float_crossing_is_not_double_scored(self):
        # Phase 4 final checkpoint verification — real Project Barn data
        # showed "Newly critical" (+35) and "Newly negative" (+30) BOTH
        # firing for the SAME single crossing event whenever float moved
        # from strictly positive to strictly negative in one step (e.g.
        # 3.0d -> -0.875d), inflating the score to 65 points for one
        # fact. Only ONE driver may score this crossing.
        v1 = _version('v1', 'Update 1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=3.0)])
        v2 = _version('v2', 'Update 2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-0.875)])
        result = build_float_erosion_trend([v1, v2], 'proj1')
        w = result['warnings'][0]
        self.assertEqual(len(w['evidence']), 1)
        self.assertIn('now critical', w['evidence'][0])
        self.assertEqual(w['riskScore'], 35.0)
        # The observational count still reflects the real fact.
        self.assertEqual(result['summary']['newlyNegativeFloatCount'], 1)
        self.assertEqual(result['summary']['newlyCriticalCount'], 1)

    def test_float_already_at_zero_escalating_to_negative_is_a_distinct_signal(self):
        # The narrow case the fix must still score: float was ALREADY at
        # the critical threshold (0, not "newly" critical) and THEN goes
        # negative — genuinely new information, not a crossing "newly
        # critical" already described.
        v1 = _version('v1', 'Update 1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=0.0)])
        v2 = _version('v2', 'Update 2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-2.0)])
        result = build_float_erosion_trend([v1, v2], 'proj1')
        w = result['warnings'][0]
        self.assertIn('now negative', ' '.join(w['evidence']))
        self.assertNotIn('now critical', ' '.join(w['evidence']))  # was already critical, not "newly"
        self.assertEqual(result['summary']['newlyCriticalCount'], 0)
        self.assertEqual(result['summary']['newlyNegativeFloatCount'], 1)

    def test_completed_activity_float_erosion_is_a_historical_finding_not_active_risk(self):
        # Phase 4C item 3 — a MATCHED pair proves the activity existed in
        # both versions, never that it still represents FUTURE risk. An
        # activity with an actual finish date (is_activity_complete) must
        # never contribute to active-future-risk totals.
        v1 = _version('v1', 'Update 1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'Update 2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0, finish='2026-01-07')])
        result = build_float_erosion_trend([v1, v2], 'proj1')
        self.assertEqual(result['warnings'], [])  # never counted as active risk
        self.assertEqual(len(result['historicalFindings']), 1)
        hf = result['historicalFindings'][0]
        self.assertEqual(hf['exposureType'], 'HISTORICAL_FINDING')
        self.assertEqual(hf['activityStatus'], 'COMPLETE')
        self.assertEqual(result['summary']['activeWarningCount'], 0)
        self.assertEqual(result['summary']['historicalFindingCount'], 1)

    def test_in_progress_activity_float_erosion_is_still_active_future_risk(self):
        v1 = _version('v1', 'Update 1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'Update 2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0, start='2026-01-02')])
        result = build_float_erosion_trend([v1, v2], 'proj1')
        self.assertEqual(len(result['warnings']), 1)
        self.assertEqual(result['warnings'][0]['exposureType'], 'ACTIVE_FUTURE_RISK')
        self.assertEqual(result['warnings'][0]['activityStatus'], 'IN_PROGRESS')

    def test_newly_critical_and_newly_negative_are_both_counted_when_both_apply(self):
        v1 = _version('v1', 'Update 1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'Update 2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)])
        result = build_float_erosion_trend([v1, v2], 'proj1')
        self.assertEqual(result['summary']['newlyCriticalCount'], 1)
        self.assertEqual(result['summary']['newlyNegativeFloatCount'], 1)

    def test_repeated_erosion_across_three_steps_is_flagged(self):
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=20.0)]),
            _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=14.0)]),
            _version('v3', 'U3', '2026-01-15', [make_activity('A1', dur=5.0, total_float=8.0)]),
            _version('v4', 'U4', '2026-01-22', [make_activity('A1', dur=5.0, total_float=2.0)]),
        ]
        result = build_float_erosion_trend(versions, 'proj1')
        warning = next(w for w in result['warnings'] if w['entityId'] == 'A1')
        self.assertIn('consecutive updates', ' '.join(warning['evidence']))
        self.assertEqual(result['summary']['repeatedErosionCount'], 1)

    def test_float_improvement_produces_no_warning(self):
        v1 = _version('v1', 'Update 1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=-5.0)])
        v2 = _version('v2', 'Update 2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=10.0)])
        result = build_float_erosion_trend([v1, v2], 'proj1')
        self.assertEqual(result['warnings'], [])

    def test_removed_activity_is_never_scored(self):
        v1 = _version('v1', 'Update 1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=-20.0)])
        v2 = _version('v2', 'Update 2', '2026-01-08', [])  # A1 removed
        result = build_float_erosion_trend([v1, v2], 'proj1')
        self.assertEqual(result['warnings'], [])


class ScheduleReliabilityTrendTests(SimpleTestCase):
    def test_insufficient_history_with_only_a_single_version(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, finish='2026-01-06', earlyFinish='2026-01-06')])
        result = compute_schedule_reliability_trend([v1])
        self.assertFalse(result['available'])
        self.assertEqual(result['reason'], 'INSUFFICIENT_HISTORY')

    def test_exactly_two_versions_with_a_usable_step_is_sufficient(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, finish=None, earlyFinish='2026-01-06')])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, finish='2026-01-07', earlyFinish='2026-01-07')])
        result = compute_schedule_reliability_trend([v1, v2])
        self.assertTrue(result['available'])

    def test_missed_finish_commitment_lowers_reliability(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, finish=None, earlyFinish='2026-01-05')])
        v2 = _version('v2', 'U2', '2026-01-10', [make_activity('A1', dur=5.0, finish=None, earlyFinish='2026-01-20', pct_complete=50.0)])
        v3 = _version('v3', 'U3', '2026-01-25', [make_activity('A1', dur=5.0, finish=None, earlyFinish='2026-01-30', pct_complete=80.0)])
        result = compute_schedule_reliability_trend([v1, v2, v3])
        self.assertTrue(result['available'])
        self.assertIsNotNone(result['finishReliabilityPct'])
        self.assertLess(result['finishReliabilityPct'], 100.0)


class ProcurementClassificationTests(SimpleTestCase):
    def test_name_keyword_match_is_labeled_inferred(self):
        a = make_activity('A1', name='Deliver equipment to site', dur=5.0)
        result = classify_procurement_activities([a])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['classificationSource'], 'INFERRED_FROM_NAME')
        self.assertEqual(result[0]['procurementPhase'], 'DELIVERY')

    def test_verified_udf_metadata_takes_priority_over_name(self):
        a = make_activity('A1', name='Generic Task', dur=5.0, udfs={'Procurement Stage': 'FABRICATION'})
        result = classify_procurement_activities([a])
        self.assertEqual(result[0]['classificationSource'], 'VERIFIED_METADATA')
        self.assertEqual(result[0]['procurementPhase'], 'FABRICATION')

    def test_activity_with_no_procurement_signal_is_not_classified(self):
        a = make_activity('A1', name='Pour Concrete Slab', dur=5.0)
        result = classify_procurement_activities([a])
        self.assertEqual(result, [])


class ProcurementRiskTests(SimpleTestCase):
    def test_installation_exposure_requires_a_real_relationship(self):
        procurement = make_activity('P1', name='Deliver equipment to site', dur=5.0,
                                     successors=[{'actId': 'I1', 'relType': 'FS', 'lagDays': 0}])
        install = make_activity('I1', name='Install Equipment', dur=5.0,
                                 predecessors=[{'actId': 'P1', 'relType': 'FS', 'lagDays': 0}])
        versions = [_version('v1', 'U1', '2026-01-01', [procurement, install])]
        result = build_procurement_risk(versions, 'proj1')
        self.assertEqual(len(result['installationExposure']), 1)
        self.assertEqual(result['installationExposure'][0]['downstreamActivityRawId'], 'I1')

    def test_no_exposure_invented_without_a_real_relationship(self):
        procurement = make_activity('P1', name='Deliver equipment to site', dur=5.0)
        unrelated = make_activity('I1', name='Install Equipment', dur=5.0)  # no relationship at all
        versions = [_version('v1', 'U1', '2026-01-01', [procurement, unrelated])]
        result = build_procurement_risk(versions, 'proj1')
        self.assertEqual(result['installationExposure'], [])

    def test_procurement_float_erosion_warning_is_marked_inferred_confidence(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=-5.0)])
        result = build_procurement_risk([v1, v2], 'proj1')
        self.assertEqual(len(result['warnings']), 1)
        self.assertEqual(result['warnings'][0]['category'], 'PROCUREMENT_RISK')
        self.assertEqual(result['warnings'][0]['confidence'], CONFIDENCE_INFERRED)


class LogicAndConstraintRiskTests(SimpleTestCase):
    """Phase 4C item 5 — integrates EXISTING engines (update_intelligence,
    schedule_logic_intelligence, quality_engine) — never a new logic or
    quality engine."""

    def test_fewer_than_two_versions_is_unavailable(self):
        result = build_logic_and_constraint_risk([_version('v1', 'U1', '2026-01-01', [])], 'proj1')
        self.assertFalse(result['available'])

    def test_relationship_removal_is_flagged_as_logic_change(self):
        v1 = _version('v1', 'U1', '2026-01-01', [
            make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]),
            make_activity('A2', dur=5.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}]),
        ])
        v2 = _version('v2', 'U2', '2026-01-08', [
            make_activity('A1', dur=5.0, successors=[]),
            make_activity('A2', dur=5.0, predecessors=[]),
        ])
        result = build_logic_and_constraint_risk([v1, v2], 'proj1')
        logic_warnings = [w for w in result['warnings'] if w['category'] == 'LOGIC_CHANGE']
        self.assertEqual({w['entityId'] for w in logic_warnings}, {'A1', 'A2'})

    def test_constraint_addition_is_flagged(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0)])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, constraintType='CS_MSOA', constraintDate='2026-02-01')])
        result = build_logic_and_constraint_risk([v1, v2], 'proj1')
        constraint_warnings = [w for w in result['warnings'] if w['category'] == 'CONSTRAINT_RISK']
        self.assertEqual(len(constraint_warnings), 1)
        self.assertEqual(constraint_warnings[0]['entityId'], 'A1')

    def test_secondary_constraint_change_is_distinguished_from_primary(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0)])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, constraint2Type='CS_MEOB', constraint2Date='2026-02-01')])
        result = build_logic_and_constraint_risk([v1, v2], 'proj1')
        w = next(w for w in result['warnings'] if w['category'] == 'CONSTRAINT_RISK')
        self.assertIn('A secondary constraint (constraint2Type) was added, removed, or modified.', ' '.join(w['evidence']))

    def test_calendar_assignment_change_is_flagged(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, calendarName='5 Day Workweek')])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, calendarName='6 Day Workweek')])
        result = build_logic_and_constraint_risk([v1, v2], 'proj1')
        cal_warnings = [w for w in result['warnings'] if w['category'] == 'CALENDAR_ASSIGNMENT_CHANGE']
        self.assertEqual(len(cal_warnings), 1)
        self.assertIn("'5 Day Workweek' to '6 Day Workweek'", ' '.join(cal_warnings[0]['evidence']))

    def test_observed_wbs_path_change_never_claims_a_confirmed_relocation(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, wbsPath='Area A > Phase 1')])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, wbsPath='Area A > Phase 2')])
        result = build_logic_and_constraint_risk([v1, v2], 'proj1')
        wbs_warnings = [w for w in result['warnings'] if w['category'] == 'WBS_PATH_CHANGE']
        self.assertEqual(len(wbs_warnings), 1)
        self.assertIn('never a confirmed individual relocation', wbs_warnings[0]['reason'])

    def test_schedule_quality_deterioration_trend_is_project_level(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)])
        result = build_logic_and_constraint_risk([v1, v2], 'proj1')
        quality_warnings = [w for w in result['warnings'] if w['category'] == 'SCHEDULE_QUALITY_DETERIORATION']
        self.assertEqual(len(quality_warnings), 1)
        self.assertEqual(quality_warnings[0]['entityType'], 'PROJECT')
        self.assertTrue(result['qualityTrend']['deteriorated'])

    def test_no_change_at_all_produces_no_warnings(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=10.0)])
        result = build_logic_and_constraint_risk([v1, v2], 'proj1')
        self.assertEqual(result['warnings'], [])


class BuildEarlyWarningsTests(SimpleTestCase):
    def test_orchestrator_combines_milestone_and_float_warnings_without_duplication(self):
        v1 = _version('v1', 'U1', '2026-01-01', [
            make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-01'),
            make_activity('A1', dur=5.0, total_float=10.0),
        ])
        v2 = _version('v2', 'U2', '2026-01-08', [
            make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-10'),
            make_activity('A1', dur=5.0, total_float=-5.0),
        ])
        v3 = _version('v3', 'U3', '2026-01-15', [
            make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-20'),
            make_activity('A1', dur=5.0, total_float=-8.0),
        ])
        v4 = _version('v4', 'U4', '2026-01-22', [
            make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-28'),
            make_activity('A1', dur=5.0, total_float=-10.0),
        ])
        result = build_early_warnings('proj1', [v1, v2, v3, v4], milestone_ids=['MS1'])
        categories = {w['category'] for w in result['warnings']}
        self.assertIn('MILESTONE_FORECAST_DETERIORATION', categories)
        self.assertIn('FLOAT_EROSION', categories)
        self.assertEqual(result['warningCount'], len(result['warnings']))
        self.assertEqual(sum(result['countsBySeverity'].values()), result['warningCount'])

    def test_procurement_classified_activity_does_not_double_count_as_plain_float_erosion(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=-5.0)])
        result = build_early_warnings('proj1', [v1, v2])
        p1_warnings = [w for w in result['warnings'] if w['entityId'] == 'P1']
        self.assertEqual(len(p1_warnings), 1)
        self.assertEqual(p1_warnings[0]['category'], 'PROCUREMENT_RISK')

    def test_no_milestone_ids_supplied_skips_milestone_analysis_without_crashing(self):
        v1 = _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)])
        v2 = _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)])
        result = build_early_warnings('proj1', [v1, v2])
        self.assertIsNone(result['milestoneHistory'])

    def test_imported_schedule_milestone_is_analyzed_without_any_milestone_definition(self):
        # Phase 4B item 2 — the core fix: a real imported milestone
        # (isMilestone=True) must be analyzed for deterioration even
        # when the caller supplies NO milestone_ids at all (i.e. no
        # MilestoneDefinition rows exist for this project).
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-01')]),
            _version('v2', 'U2', '2026-01-08', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-10')]),
            _version('v3', 'U3', '2026-01-15', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-20')]),
            _version('v4', 'U4', '2026-01-22', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-28')]),
        ]
        result = build_early_warnings('proj1', versions)  # no milestone_ids supplied
        self.assertIsNotNone(result['milestoneHistory'])
        ms_warnings = [w for w in result['warnings'] if w['category'] == 'MILESTONE_FORECAST_DETERIORATION']
        self.assertEqual(len(ms_warnings), 1)
        self.assertEqual(ms_warnings[0]['milestoneSource'], MILESTONE_SOURCE_IMPORTED)
        self.assertFalse(ms_warnings[0]['isContractual'])
        self.assertEqual(result['importedMilestoneCount'], 1)
        self.assertEqual(result['userDesignatedMilestoneCount'], 0)

    def test_contractual_milestone_ids_label_without_affecting_imported_detection(self):
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-01')]),
            _version('v2', 'U2', '2026-01-08', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-10')]),
            _version('v3', 'U3', '2026-01-15', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-20')]),
            _version('v4', 'U4', '2026-01-22', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-28')]),
        ]
        result = build_early_warnings('proj1', versions, contractual_milestone_ids=['MS1'])
        ms_warnings = [w for w in result['warnings'] if w['category'] == 'MILESTONE_FORECAST_DETERIORATION']
        self.assertTrue(ms_warnings[0]['isContractual'])
        self.assertEqual(result['contractualMilestoneCount'], 1)

    def test_same_day_revision_does_not_inflate_a_milestone_deterioration_streak(self):
        # Phase 4B item 3 — two SAME-day uploads, each individually
        # later than the one before, must count as ONE deterioration
        # step, not two — otherwise a genuine 2-update deterioration
        # could cross the 3-consecutive threshold purely from a same-
        # day revision, never a real third update.
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-01')]),
            _version('v2', 'U2', '2026-01-08', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-10')]),
            _version('v3a', 'Same Day A', '2026-01-15', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-15')]),
            _version('v3b', 'Same Day B', '2026-01-15', [make_activity('MS1', dur=0.0, is_milestone=True, finish=None, earlyFinish='2026-03-20')]),
        ]
        result = build_early_warnings('proj1', versions)
        ms_warnings = [w for w in result['warnings'] if w['category'] == 'MILESTONE_FORECAST_DETERIORATION']
        # Only 2 real observation points deteriorated (v1->v2, v2->collapsed v3) — below the 3-update threshold.
        self.assertEqual(ms_warnings, [])
        self.assertEqual(len(result['observationPeriods']), 3)
        self.assertTrue(result['observationPeriods'][-1]['isSameDayRevision'])
        # But every raw version is still listed, never hidden.
        self.assertEqual(len(result['versionsAnalyzed']), 4)

    def test_warning_count_and_unique_entity_count_are_distinguished(self):
        # This fixture's negative-float activity also trips a genuine,
        # separate project-level SCHEDULE_QUALITY_DETERIORATION signal
        # (quality_engine's own negative_float check) — two warnings,
        # two distinct entities (the activity and the project itself).
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)]),
            _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)]),
        ]
        result = build_early_warnings('proj1', versions)
        self.assertEqual(result['warningCount'], 2)
        self.assertEqual(result['uniqueEntityCount'], 2)
        categories = {w['category'] for w in result['warnings']}
        self.assertEqual(categories, {'FLOAT_EROSION', 'SCHEDULE_QUALITY_DETERIORATION'})
        self.assertIn('warningCountCaveat', result['methodology'])

    def test_methodology_disclosure_is_always_present(self):
        result = build_early_warnings('proj1', [_version('v1', 'U1', '2026-01-01', [])])
        self.assertIn('riskScoring', result['methodology'])
        self.assertIn(CONFIDENCE_VERIFIED, result['methodology']['confidenceVocabulary'])


class HistoricalRiskTrendTests(SimpleTestCase):
    """Phase 4C item 6 — never fabricates a historical score; a warning
    no longer detected is never automatically presented as resolved."""

    def test_fewer_than_three_versions_is_unavailable(self):
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)]),
            _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)]),
        ]
        result = build_historical_risk_trend('proj1', versions)
        self.assertFalse(result['available'])

    def test_newly_detected_warning_across_the_latest_step(self):
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0), make_activity('A2', dur=5.0, total_float=10.0)]),
            _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=10.0), make_activity('A2', dur=5.0, total_float=10.0)]),
            _version('v3', 'U3', '2026-01-15', [make_activity('A1', dur=5.0, total_float=10.0), make_activity('A2', dur=5.0, total_float=-5.0)]),
        ]
        result = build_historical_risk_trend('proj1', versions)
        self.assertTrue(result['available'])
        newly_ids = {w['entityId'] for w in result['newlyDetected']}
        self.assertIn('A2', newly_ids)

    def test_persistent_warning_present_in_both_registers(self):
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)]),
            _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)]),
            _version('v3', 'U3', '2026-01-15', [make_activity('A1', dur=5.0, total_float=-8.0)]),
        ]
        result = build_historical_risk_trend('proj1', versions)
        persistent_ids = {w['entityId'] for w in result['persistent']}
        self.assertIn('A1', persistent_ids)
        self.assertEqual(result['newlyDetected'], [])

    def test_no_longer_detected_is_never_labeled_resolved(self):
        # A1 erodes v1->v2 (a warning in the "previous" register), then
        # RECOVERS v2->v3 (no erosion/criticality driver fires for that
        # step) — the warning genuinely stops appearing in "current".
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)]),
            _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)]),
            _version('v3', 'U3', '2026-01-15', [make_activity('A1', dur=5.0, total_float=20.0)]),
        ]
        result = build_historical_risk_trend('proj1', versions)
        no_longer_ids = {w['entityId'] for w in result['noLongerDetected']}
        self.assertIn('A1', no_longer_ids)
        self.assertIn('NOT automatically resolved', result['caveat'])

    def test_stable_identity_survives_the_source_version_changing(self):
        # The underlying warningId embeds the source version id (and so
        # legitimately differs between the two registers compared here)
        # — the trend must still correctly recognize the SAME activity's
        # SAME category as persistent via the stable (category, entityId) key.
        versions = [
            _version('v1', 'U1', '2026-01-01', [make_activity('A1', dur=5.0, total_float=10.0)]),
            _version('v2', 'U2', '2026-01-08', [make_activity('A1', dur=5.0, total_float=-5.0)]),
            _version('v3', 'U3', '2026-01-15', [make_activity('A1', dur=5.0, total_float=-8.0)]),
        ]
        current = build_early_warnings('proj1', versions)
        previous = build_early_warnings('proj1', versions[:-1])
        current_a1 = next(w for w in current['warnings'] if w['entityId'] == 'A1')
        previous_a1 = next(w for w in previous['warnings'] if w['entityId'] == 'A1')
        self.assertNotEqual(current_a1['warningId'], previous_a1['warningId'])
        result = build_historical_risk_trend('proj1', versions)
        persistent_ids = {w['entityId'] for w in result['persistent']}
        self.assertIn('A1', persistent_ids)
