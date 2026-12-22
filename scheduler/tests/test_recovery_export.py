"""
Recovery Scenario Simulator — Excel export tests (ScheduleIQ 2.0 Phase
3B, item 5). Direct unit tests of the export module — no HTTP/DB
involved; protects the export module's own formatting rules (no fake
zeros, formula-injection guarding, correct sheet/row counts) rather
than re-testing recovery_engine.py's calculations, which
test_recovery_cpm_validation.py already covers.
"""
from io import BytesIO

from django.test import SimpleTestCase
from openpyxl import load_workbook

from scheduler.recovery_export import generate_scenario_excel, generate_scenario_comparison_excel


def _available_result(**overrides):
    result = {
        'available': True,
        'currentForecastFinish': '2026-03-01',
        'scenarioForecastFinish': '2026-02-20',
        'recoveryDays': 9,
        'appliedActions': [],
        'advisoryActions': [],
        'warnings': [],
        'affectedActivityIds': ['A1'],
        'scenarioCriticalPathActivityIds': ['A1'],
        'unresolvedGroups': 0,
        'calendarConfidence': {'activitiesWithCalendar': 2, 'totalActivities': 2, 'available': True},
        'constraintCoverage': {'applied': {'CS_MSOA': 1}, 'unsupported': {}},
        'progressHandling': {'outOfSequenceCount': 0, 'totalActivities': 2},
        'milestoneImpact': [
            {'activityId': 'MS1', 'activityName': 'Substantial Completion', 'currentForecastFinish': '2026-03-01',
             'scenarioForecastFinish': '2026-02-20', 'movementDays': 9,
             'currentBaselineVarianceDays': 20, 'scenarioBaselineVarianceDays': 11, 'varianceRecoveredDays': 9},
        ],
        'sideEffects': {
            'improvedCount': 1, 'worsenedCount': 0, 'unchangedCount': 0,
            'newlyCriticalCount': 0, 'leftCriticalPathCount': 0,
            'newlyNegativeFloatCount': 0, 'recoveredFromNegativeFloatCount': 0,
        },
        'ganttComparison': [
            {'activityId': 'A1', 'activityName': 'Fab & Deliver', 'isMilestone': False,
             'currentStart': '2026-01-01', 'currentFinish': '2026-01-20',
             'scenarioStart': '2026-01-01', 'scenarioFinish': '2026-01-11',
             'currentCritical': True, 'scenarioCritical': True, 'movementDays': 9},
        ],
        'projectBaselineRecovery': None,
        'disclaimer': 'ScheduleIQ Scenario Calculation — never presented as imported P6 CPM.',
    }
    result.update(overrides)
    return result


class GenerateScenarioExcelTests(SimpleTestCase):
    def test_workbook_valid_with_expected_sheets(self):
        xlsx = generate_scenario_excel('Accelerate Fab', 'Project Barn', '2026-06-10 Update', [
            {'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': 11.0},
        ], _available_result())
        self.assertTrue(xlsx.startswith(b'PK'))
        wb = load_workbook(BytesIO(xlsx))
        self.assertEqual(wb.sheetnames, ['Scenario Summary', 'Applied Actions', 'Milestone Impact', 'Before-After Activities', 'Side Effects'])

    def test_blocked_scenario_writes_reason_only(self):
        xlsx = generate_scenario_excel('Blocked', 'Project Barn', 'v1', [], {
            'available': False, 'reason': 'Unresolved Activity Code ambiguity affects the relationship network.',
        })
        wb = load_workbook(BytesIO(xlsx))
        ws = wb.active
        values = [v for row in ws.iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('Unresolved Activity Code ambiguity' in str(v) for v in values))

    def test_missing_value_written_as_unavailable_not_fake_zero(self):
        result = _available_result()
        result['milestoneImpact'][0]['varianceRecoveredDays'] = None
        xlsx = generate_scenario_excel('S1', 'Project Barn', 'v1', [], result)
        wb = load_workbook(BytesIO(xlsx))
        ws = wb['Milestone Impact']
        header_idx = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row[0] == 'Activity ID')
        data_row = next(row for row in ws.iter_rows(min_row=header_idx + 1, values_only=True) if row[0] == 'MS1')
        self.assertEqual(data_row[-1], 'Unavailable')

    def test_before_after_activities_sheet_row_count_matches_gantt_comparison(self):
        xlsx = generate_scenario_excel('S1', 'Project Barn', 'v1', [], _available_result())
        wb = load_workbook(BytesIO(xlsx))
        ws = wb['Before-After Activities']
        header_idx = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row[0] == 'Activity ID')
        data_rows = [r for r in ws.iter_rows(min_row=header_idx + 1, values_only=True) if r[0]]
        self.assertEqual(len(data_rows), 1)
        self.assertEqual(data_rows[0][0], 'A1')

    def test_before_after_activities_sheet_distinguishes_actual_from_calculated_dates(self):
        result = _available_result()
        result['ganttComparison'][0]['hasActualStart'] = True
        result['ganttComparison'][0]['hasActualFinish'] = False
        xlsx = generate_scenario_excel('S1', 'Project Barn', 'v1', [], result)
        wb = load_workbook(BytesIO(xlsx))
        ws = wb['Before-After Activities']
        header_idx = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row[0] == 'Activity ID')
        header = next(ws.iter_rows(min_row=header_idx, max_row=header_idx, values_only=True))
        self.assertIn('Before Start Is Actual', header)
        self.assertIn('Before Finish Is Actual', header)
        data_row = next(r for r in ws.iter_rows(min_row=header_idx + 1, values_only=True) if r[0] == 'A1')
        self.assertEqual(data_row[header.index('Before Start Is Actual')], 'Yes')
        self.assertEqual(data_row[header.index('Before Finish Is Actual')], 'No')

    def test_formula_injection_prefix_is_neutralized(self):
        result = _available_result()
        result['ganttComparison'][0]['activityName'] = '=SUM(A1:A9)'
        xlsx = generate_scenario_excel('S1', 'Project Barn', 'v1', [], result)
        wb = load_workbook(BytesIO(xlsx))
        ws = wb['Before-After Activities']
        values = [v for row in ws.iter_rows(values_only=True) for v in row if isinstance(v, str)]
        self.assertTrue(any(v.startswith("'=SUM") for v in values))
        self.assertFalse(any(v == '=SUM(A1:A9)' for v in values))


class GenerateScenarioComparisonExcelTests(SimpleTestCase):
    def _comparison(self, **overrides):
        comparison = {
            'available': True, 'scenarioCount': 2, 'bestScenarioId': 's1',
            'rows': [
                {'scenarioId': 's1', 'scenarioName': 'Accelerate Fab', 'available': True,
                 'importedForecastFinish': '2026-03-10', 'controlForecastFinish': '2026-03-01',
                 'scenarioForecastFinish': '2026-02-20', 'contractualCompletionDate': '2026-02-15',
                 'recoveryDaysAgainstControl': 9, 'remainingContractualDelayDays': 5,
                 'newlyCriticalCount': 0, 'affectedActivityCount': 1},
                {'scenarioId': 's2', 'scenarioName': 'Add Shift', 'available': True,
                 'importedForecastFinish': '2026-03-10', 'controlForecastFinish': '2026-03-01',
                 'scenarioForecastFinish': '2026-02-25', 'contractualCompletionDate': '2026-02-15',
                 'recoveryDaysAgainstControl': 4, 'remainingContractualDelayDays': 10,
                 'newlyCriticalCount': 1, 'affectedActivityCount': 2},
            ],
            'disclaimer': 'Comparing scenarios does not recalculate anything.',
            'recommendationsSuppressed': False,
            'recommendationCaveat': 'A positive modeled-recovery figure alone never establishes a recommended scenario.',
        }
        comparison.update(overrides)
        return comparison

    def test_workbook_valid_with_one_row_per_scenario(self):
        comparison = self._comparison()
        xlsx = generate_scenario_comparison_excel(comparison, 'Project Barn')
        self.assertTrue(xlsx.startswith(b'PK'))
        wb = load_workbook(BytesIO(xlsx))
        ws = wb.active
        header_idx = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row[0] == 'Scenario')
        data_rows = list(ws.iter_rows(min_row=header_idx + 1, max_row=header_idx + len(comparison['rows']), values_only=True))
        self.assertEqual(len(data_rows), 2)
        self.assertEqual({r[0] for r in data_rows}, {'Accelerate Fab', 'Add Shift'})

    def test_unavailable_comparison_writes_reason(self):
        xlsx = generate_scenario_comparison_excel({'available': False, 'reason': 'Different source versions.'}, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb.active.iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('Different source versions' in str(v) for v in values))

    def test_best_scenario_marked_yes_exactly_once(self):
        xlsx = generate_scenario_comparison_excel(self._comparison(), 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        ws = wb.active
        header_idx = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row[0] == 'Scenario')
        data_rows = [r for r in ws.iter_rows(min_row=header_idx + 1, values_only=True) if r[0]]
        best_flags = [r[-1] for r in data_rows]
        self.assertEqual(best_flags.count('Yes'), 1)

    def test_recommendation_caveat_always_written_alongside_best_scenario(self):
        # Phase 4 item 2 — "Best Scenario" must never stand alone in the
        # exported workbook either.
        xlsx = generate_scenario_comparison_excel(self._comparison(), 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb.active.iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('never establishes a recommended scenario' in str(v) for v in values))

    def test_recommendation_suppressed_caveat_written_when_control_run_hard_blocked(self):
        comparison = self._comparison(
            bestScenarioId=None, recommendationsSuppressed=True,
            recommendationCaveat='no scenario can be presented as a recommendation of any kind.',
        )
        xlsx = generate_scenario_comparison_excel(comparison, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb.active.iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('no scenario can be presented as a recommendation' in str(v) for v in values))

    def test_no_best_scenario_writes_unavailable_never_a_wrong_name(self):
        # Phase 3C real-data finding: when every scenario ties at zero
        # recovery, compare_recovery_scenarios withholds bestScenarioId
        # entirely — the export must say "Unavailable", never fall back
        # to naming some scenario anyway.
        comparison = self._comparison(bestScenarioId=None)
        for row in comparison['rows']:
            row['recoveryDaysAgainstControl'] = 0
        xlsx = generate_scenario_comparison_excel(comparison, 'Project Barn')
        wb = load_workbook(BytesIO(xlsx))
        values = [v for row in wb.active.iter_rows(values_only=True) for v in row if v]
        self.assertTrue(any('Best Scenario: Unavailable' in str(v) for v in values))
        header_idx = next(i for i, row in enumerate(wb.active.iter_rows(values_only=True), start=1) if row[0] == 'Scenario')
        data_rows = list(wb.active.iter_rows(min_row=header_idx + 1, max_row=header_idx + len(comparison['rows']), values_only=True))
        self.assertEqual([r[-1] for r in data_rows], ['No', 'No'])
