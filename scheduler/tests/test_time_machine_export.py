import io

from django.test import SimpleTestCase
from openpyxl import load_workbook

from scheduler.time_machine_export import (
    generate_milestone_evolution_excel, generate_criticality_trend_excel,
    generate_relationship_changes_excel, generate_calendar_changes_excel,
    generate_wbs_changes_excel, generate_executive_summary_excel, generate_activity_history_excel, _safe,
)


class SafeCellTests(SimpleTestCase):
    def test_leading_equals_sign_is_neutralized(self):
        self.assertEqual(_safe('=SUM(A1:A9)'), "'=SUM(A1:A9)")

    def test_leading_plus_minus_at_neutralized(self):
        self.assertEqual(_safe('+1+1'), "'+1+1")
        self.assertEqual(_safe('-cmd|calc'), "'-cmd|calc")
        self.assertEqual(_safe('@SUM(1)'), "'@SUM(1)")

    def test_ordinary_text_untouched(self):
        self.assertEqual(_safe('Pour Foundation'), 'Pour Foundation')

    def test_non_string_untouched(self):
        self.assertEqual(_safe(42), 42)
        self.assertEqual(_safe(None), None)


def _load_first_sheet(xlsx_bytes):
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    return wb, wb.worksheets[0]


class MilestoneEvolutionExportTests(SimpleTestCase):
    def test_formula_injection_in_activity_name_is_neutralized(self):
        entries = [{
            'activityId': 'MS1', 'activityName': '=HYPERLINK("http://evil")', 'isContractual': True,
            'rows': [{'versionLabel': 'v1', 'dataDate': '2026-01-01', 'present': True,
                      'forecastFinish': '2026-06-01', 'actualFinish': None, 'totalFloat': 5.0,
                      'movementFromPreviousDays': None, 'baselineVarianceDays': None}],
        }]
        xlsx = generate_milestone_evolution_excel(entries, 'Barn Project', '2026-01-01 to 2026-06-01')
        wb, ws = _load_first_sheet(xlsx)
        found = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and 'HYPERLINK' in c.value]
        self.assertTrue(found)
        self.assertTrue(found[0].startswith("'"))

    def test_missing_values_render_as_unavailable_not_zero(self):
        entries = [{
            'activityId': 'MS1', 'activityName': 'Turnover', 'isContractual': False,
            'rows': [{'versionLabel': 'v1', 'dataDate': None, 'present': True,
                      'forecastFinish': None, 'actualFinish': None, 'totalFloat': None,
                      'movementFromPreviousDays': None, 'baselineVarianceDays': None}],
        }]
        xlsx = generate_milestone_evolution_excel(entries, 'X', 'period')
        wb, ws = _load_first_sheet(xlsx)
        values = [c.value for row in ws.iter_rows() for c in row]
        self.assertIn('Unavailable', values)
        self.assertNotIn(0, values)

    def test_data_date_written_as_native_excel_date(self):
        entries = [{
            'activityId': 'MS1', 'activityName': 'Turnover', 'isContractual': False,
            'rows': [{'versionLabel': 'v1', 'dataDate': '2026-03-15', 'present': True,
                      'forecastFinish': '2026-06-01', 'actualFinish': None, 'totalFloat': 5.0,
                      'movementFromPreviousDays': None, 'baselineVarianceDays': None}],
        }]
        xlsx = generate_milestone_evolution_excel(entries, 'X', 'period')
        wb, ws = _load_first_sheet(xlsx)
        import datetime
        date_cells = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, (datetime.date, datetime.datetime))]
        self.assertTrue(date_cells)

    def test_activity_id_forced_to_text_format(self):
        entries = [{
            'activityId': '1000', 'activityName': 'Numeric-looking ID', 'isContractual': False,
            'rows': [{'versionLabel': 'v1', 'dataDate': '2026-01-01', 'present': True,
                      'forecastFinish': '2026-06-01', 'actualFinish': None, 'totalFloat': 5.0,
                      'movementFromPreviousDays': None, 'baselineVarianceDays': None}],
        }]
        xlsx = generate_milestone_evolution_excel(entries, 'X', 'period')
        wb, ws = _load_first_sheet(xlsx)
        id_cell = next(c for row in ws.iter_rows() for c in row if c.value == '1000')
        self.assertEqual(id_cell.number_format, '@')


class ActivityHistoryExportTests(SimpleTestCase):
    def _result(self, **overrides):
        base = {
            'activityId': 'A1', 'firstAppearedIndex': 0, 'everDisappeared': False, 'reappeared': False,
            'rows': [{
                'versionId': 'v1', 'versionLabel': 'v1', 'dataDate': '2026-01-01', 'present': True,
                'activityName': 'Pour Foundation', 'wbs': 'Foundations', 'area': 'North Yard',
                'originalDuration': 10.0, 'remainingDuration': 5.0,
                'forecastStart': '2026-01-01', 'forecastFinish': '2026-01-10', 'actualStart': None, 'actualFinish': None,
                'status': 'TK_Active', 'pctComplete': 50.0, 'totalFloat': 3.0,
                'totalFloatCriticality': False, 'longestPathStatus': 'UNKNOWN_LEGACY',
                'calendarName': '5 Day', 'constraintType': '', 'constraintDate': None,
                'predecessorCount': 1, 'successorCount': 1,
                'predecessors': [{'actId': 'raw100', 'relType': 'FS', 'lagDays': 0}],
                'successors': [{'actId': 'raw200', 'relType': 'FS', 'lagDays': 2}],
            }],
        }
        base.update(overrides)
        return base

    def test_two_sheets_produced(self):
        xlsx = generate_activity_history_excel(self._result(), 'X', 'Pour Foundation', 'period')
        wb = load_workbook(io.BytesIO(xlsx))
        self.assertEqual(wb.sheetnames, ['Activity History', 'Relationships'])

    def test_absent_row_never_fabricates_a_status_or_zero(self):
        result = self._result(rows=[{'versionId': 'v1', 'versionLabel': 'v1', 'dataDate': '2026-01-01', 'present': False}])
        xlsx = generate_activity_history_excel(result, 'X', 'Pour Foundation', 'period')
        wb, ws = _load_first_sheet(xlsx)
        values = [c.value for row in ws.iter_rows() for c in row]
        self.assertIn('No', values)
        self.assertNotIn(0, values)

    def test_reappeared_note_included_in_header(self):
        xlsx = generate_activity_history_excel(self._result(everDisappeared=True, reappeared=True), 'X', 'Pour Foundation', 'period')
        wb, ws = _load_first_sheet(xlsx)
        values = [str(c.value) for row in ws.iter_rows() for c in row if c.value]
        self.assertTrue(any('reappeared' in v for v in values))

    def test_relationship_sheet_lists_predecessors_and_successors(self):
        xlsx = generate_activity_history_excel(self._result(), 'X', 'Pour Foundation', 'period')
        wb = load_workbook(io.BytesIO(xlsx))
        ws2 = wb['Relationships']
        directions = [row[1].value for row in ws2.iter_rows() if row[1].value in ('Predecessor', 'Successor')]
        self.assertEqual(set(directions), {'Predecessor', 'Successor'})

    def test_criticality_label_never_ambiguous(self):
        result = self._result()
        result['rows'][0]['totalFloatCriticality'] = None
        xlsx = generate_activity_history_excel(result, 'X', 'Pour Foundation', 'period')
        wb, ws = _load_first_sheet(xlsx)
        values = [c.value for row in ws.iter_rows() for c in row]
        self.assertIn('Unavailable', values)


class CriticalityTrendExportTests(SimpleTestCase):
    def test_two_sheets_produced(self):
        trend = {
            'criticalityBasis': 'TOTAL_FLOAT_LTE_ZERO',
            'points': [{'versionId': 'v1', 'versionLabel': 'v1', 'dataDate': '2026-01-01', 'totalActivityCount': 10,
                        'criticalCount': 3, 'negativeFloatCount': 1, 'longestPathCoverage': {'verifiedCount': 0, 'coveragePct': 0}}],
            'steps': [],
        }
        xlsx = generate_criticality_trend_excel(trend, 'X', 'period')
        wb = load_workbook(io.BytesIO(xlsx))
        self.assertEqual(len(wb.worksheets), 2)

    def test_longest_path_unavailable_when_zero_verified_not_shown_as_zero(self):
        trend = {
            'criticalityBasis': 'TOTAL_FLOAT_LTE_ZERO',
            'points': [{'versionId': 'v1', 'versionLabel': 'v1', 'dataDate': '2026-01-01', 'totalActivityCount': 10,
                        'criticalCount': 3, 'negativeFloatCount': 1, 'longestPathCoverage': {'verifiedCount': 0, 'coveragePct': 0}}],
            'steps': [],
        }
        xlsx = generate_criticality_trend_excel(trend, 'X', 'period')
        wb, ws = _load_first_sheet(xlsx)
        values = [c.value for row in ws.iter_rows() for c in row]
        self.assertIn('Unavailable', values)


class RelationshipChangesExportTests(SimpleTestCase):
    def test_all_six_buckets_render(self):
        result = {
            'added': [{'predecessorId': 'A1', 'successorId': 'A2', 'relationshipType': 'FS', 'lagDays': 0.0}],
            'removed': [{'predecessorId': 'A3', 'successorId': 'A4', 'relationshipType': 'FS', 'lagDays': 0.0}],
            'typeChanged': [{'predecessorId': 'A5', 'successorId': 'A6', 'previousType': 'FS', 'currentType': 'SS'}],
            'lagChanged': [{'predecessorId': 'A7', 'successorId': 'A8', 'relationshipType': 'FS', 'previousLagDays': 1.0, 'currentLagDays': 2.0}],
            'unmatchedReferences': [{'predecessorId': 'A9', 'successorId': 'A10', 'relationshipType': 'FS', 'lagDays': 0.0, 'side': 'CURRENT_ONLY'}],
            'danglingRelationships': [{'activityId': 'A11', 'direction': 'successor', 'unresolvedActId': 'ghost', 'version': 'CURRENT'}],
        }
        xlsx = generate_relationship_changes_excel(result, 'X', 'v1', 'v2')
        wb, ws = _load_first_sheet(xlsx)
        change_types = {row[0].value for row in ws.iter_rows() if row[0].value in
                         {'Added', 'Removed', 'Type Changed', 'Lag Changed', 'Unmatched Reference', 'Dangling Reference'}}
        self.assertEqual(change_types, {'Added', 'Removed', 'Type Changed', 'Lag Changed', 'Unmatched Reference', 'Dangling Reference'})


class WbsChangesExportTests(SimpleTestCase):
    def test_coverage_note_included_in_header(self):
        result = {'added': [], 'removed': [], 'candidateRenames': [], 'parentHierarchyChanged': [], 'activitiesMoved': [],
                   'coverageNote': 'WBS nodes with no activities assigned...'}
        xlsx = generate_wbs_changes_excel(result, 'X', 'v1', 'v2')
        wb, ws = _load_first_sheet(xlsx)
        values = [c.value for row in ws.iter_rows() for c in row if c.value]
        self.assertTrue(any('WBS nodes with no activities' in str(v) for v in values))


class CalendarChangesExportTests(SimpleTestCase):
    def test_two_sheets_assignments_and_definitions(self):
        assignments = {'assignmentChanges': [{'activityId': 'A1', 'previousCalendar': '5 Day', 'currentCalendar': '6 Day'}], 'changedCount': 1}
        definitions = {'added': [], 'removed': [], 'changed': []}
        xlsx = generate_calendar_changes_excel(assignments, definitions, 'X', 'v1', 'v2')
        wb = load_workbook(io.BytesIO(xlsx))
        self.assertEqual(len(wb.worksheets), 2)


class ExecutiveSummaryExportTests(SimpleTestCase):
    def test_three_sheets_produced(self):
        overview = {
            'historicalAnalysisPeriod': {'startDataDate': '2026-01-01', 'endDataDate': '2026-06-01', 'versionsAnalyzedCount': 7},
            'hasBaseline': False,
            'completionIndicators': {'netNewlyCriticalCount': 5, 'netNoLongerCriticalCount': 2, 'netActivitiesAdded': 3, 'netActivitiesRemoved': 1},
            'relationshipChangeSummary': {'addedCount': 1, 'removedCount': 0},
            'calendarChangeSummary': {'assignmentChangedCount': 0},
            'wbsChangeSummary': {'addedCount': 0, 'removedCount': 0, 'activitiesMovedCount': 0},
            'milestoneSummary': {'contractualMilestoneCount': 1, 'milestones': [{'activityId': 'MS1', 'activityName': 'Energization', 'peakDelayDays': 30, 'currentDelayDays': 10, 'latestRecoveryDays': 20, 'hasBaseline': True}]},
            'dataQualityWarnings': ['Example warning'],
        }
        xlsx = generate_executive_summary_excel(overview, 'Barn Project')
        wb = load_workbook(io.BytesIO(xlsx))
        self.assertEqual(len(wb.worksheets), 3)
        self.assertEqual(wb.sheetnames, ['Executive Summary', 'Contractual Milestones', 'Data Quality'])
